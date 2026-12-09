"""Whole-market universe: every US-listed common stock and ADR, then a liquidity floor."""
from __future__ import annotations

import io
import re
import time

import pandas as pd

NASDAQ_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

# Security names that are not ordinary shares (warrants, units, rights, preferreds, notes, SPAC shells, closed-end funds…)
EXCLUDE = re.compile(r"\b(?:warrants?|units?|rights?|preferred|preference|notes?|debentures?|depositary shares? represent|"
                     r"acquisition corp|capital trust|% |trust preferred|closed[- ]end|income fund|municipal|etn|"
                     r"subordinated|perpetual|contingent value)\b", re.I)

# Liquidity floor (defaults; overridable from the scan script)
MIN_PRICE = 5.0
MIN_DOLLAR_VOLUME = 20e6   # 20-day average, USD


def _read(url: str) -> pd.DataFrame:
    import requests
    txt = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"}).text
    lines = [l for l in txt.splitlines() if l and not l.startswith("File Creation Time")]
    return pd.read_csv(io.StringIO("\n".join(lines)), sep="|", dtype=str)


def listings() -> pd.DataFrame:
    """All US-listed common stocks and ADRs (Nasdaq, NYSE, NYSE American, NYSE Arca, Cboe, IEX). Columns: t, name, exchange."""
    nq = _read(NASDAQ_URL)
    nq = nq[(nq["ETF"] == "N") & (nq["Test Issue"] == "N") & (nq.get("Financial Status", "N").fillna("N").isin(["N", "D"]))]
    a = pd.DataFrame({"t": nq["Symbol"], "name": nq["Security Name"], "exchange": "NASDAQ"})
    ot = _read(OTHER_URL)
    ot = ot[(ot["ETF"] == "N") & (ot["Test Issue"] == "N")]
    ex = {"A": "NYSE American", "N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "V": "IEX"}
    b = pd.DataFrame({"t": ot["ACT Symbol"], "name": ot["Security Name"], "exchange": ot["Exchange"].map(ex).fillna(ot["Exchange"])})
    df = pd.concat([a, b], ignore_index=True).dropna(subset=["t", "name"])
    df = df[~df["t"].str.contains(r"[\$\^~ ]", regex=True)]
    df = df[~df["name"].str.contains(EXCLUDE)]
    df["t"] = df["t"].str.replace(".", "-", regex=False)   # Yahoo writes class shares as BRK-B
    return df.drop_duplicates("t").reset_index(drop=True)


def download(tickers: list[str], period: str, interval: str = "1d", chunk: int = 150, pause: float = 1.0, auto_adjust=False) -> dict[str, pd.DataFrame]:
    """yfinance download in chunks (Yahoo throttles very large requests). Returns {ticker: OHLCV frame}."""
    import yfinance as yf
    from .data import _split
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        for attempt in range(3):
            try:
                raw = yf.download(part, period=period, interval=interval, group_by="ticker", auto_adjust=auto_adjust,
                                  threads=True, progress=False)
                out.update(_split(raw, part))
                break
            except Exception as e:  # noqa: BLE001
                print(f"chunk {i}: attempt {attempt + 1} failed: {e}")
                time.sleep(5 * (attempt + 1))
        time.sleep(pause)
        print(f"{time.strftime('%H:%M:%S')}   {period} prices: {min(i + chunk, len(tickers))}/{len(tickers)} requested, {len(out)} received", flush=True)
    return out


def liquid(prices: dict[str, pd.DataFrame], min_price=MIN_PRICE, min_dv=MIN_DOLLAR_VOLUME) -> list[tuple[str, float]]:
    """Tickers passing the price and 20-day average dollar-volume floor, sorted by dollar volume."""
    res = []
    for t, df in prices.items():
        df = df.dropna(subset=["Close"])
        if len(df) < 15: continue
        p = float(df["Close"].iloc[-1]); dv = float((df["Close"] * df["Volume"]).tail(20).mean())
        if p >= min_price and dv >= min_dv: res.append((t, dv))
    return sorted(res, key=lambda x: -x[1])
