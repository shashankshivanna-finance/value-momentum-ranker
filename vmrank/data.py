"""Data layer: live Yahoo Finance data through yfinance, with a bundled snapshot as fallback."""
from __future__ import annotations

import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .universe import BENCHMARKS, UNIVERSE

SNAP = Path(__file__).resolve().parent.parent / "data"
SECTOR_MAP = {"Financial Services": "Financial"}


def _f(x):
    try:
        x = float(x)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ prices
def _split(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for t in tickers:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df[["High", "Low", "Close", "Volume"] + (["Adj Close"] if "Adj Close" in df else [])].dropna(subset=["Close"])
            if len(df): out[t] = df
        except KeyError:
            pass
    return out


def live_daily(tickers=UNIVERSE, period="2y") -> dict[str, pd.DataFrame]:
    import yfinance as yf
    raw = yf.download(list(tickers), period=period, interval="1d", group_by="ticker", auto_adjust=False,
                      threads=True, progress=False)
    return _split(raw, list(tickers))


def live_monthly(tickers=tuple(UNIVERSE) + tuple(BENCHMARKS), period="11y") -> pd.DataFrame:
    import yfinance as yf
    raw = yf.download(list(tickers), period=period, interval="1mo", group_by="ticker", auto_adjust=True,
                      threads=True, progress=False)
    d = _split(raw, list(tickers))
    m = pd.DataFrame({t: df["Close"] for t, df in d.items()})
    m.index = pd.to_datetime(m.index).to_period("M")
    return m[~m.index.duplicated(keep="last")]


def snapshot_daily() -> dict[str, pd.DataFrame]:
    px = json.loads((SNAP / "snapshot_prices.json").read_text())
    out = {}
    for t, v in px.items():
        d = v["d"]
        df = pd.DataFrame({"High": d["h"], "Low": d["l"], "Close": d["c"], "Volume": d["v"]},
                          index=pd.to_datetime(d["t"], unit="s")).dropna(subset=["Close"])
        out[t] = df
    return out


def snapshot_monthly() -> pd.DataFrame:
    px = json.loads((SNAP / "snapshot_prices.json").read_text())
    cols = {}
    for t, v in px.items():
        s = pd.Series(v["m"]["a"], index=pd.to_datetime(v["m"]["t"], unit="s") + pd.Timedelta(days=3)).dropna()
        s.index = s.index.to_period("M"); cols[t] = s[~s.index.duplicated(keep="last")]
    return pd.DataFrame(cols)


# ------------------------------------------------------------------ fundamentals
def _one(t: str, light: bool = False) -> dict:
    import yfinance as yf
    tk = yf.Ticker(t)
    i = tk.info or {}
    g = lambda k: _f(i.get(k))
    mcap, shares = g("marketCap"), g("sharesOutstanding")
    rev, om = g("totalRevenue"), g("operatingMargins")
    bv = g("bookValue")
    invested = (g("totalDebt") or 0) + (bv * shares if bv and shares else 0) - (g("totalCash") or 0)
    roic = (om * rev * (1 - 0.21) / invested) if om is not None and rev and invested > 0 else None
    fcf = g("freeCashflow")
    s = dict(t=t, name=i.get("longName") or i.get("shortName") or t, sector=SECTOR_MAP.get(i.get("sector"), i.get("sector") or "Other"),
             mcap=mcap, ev=g("enterpriseValue"), shares=shares, pe=g("trailingPE"), fpe=g("forwardPE"),
             peg=g("trailingPegRatio") or g("pegRatio"), pb=g("priceToBook"), evebitda=g("enterpriseToEbitda"), evsales=g("enterpriseToRevenue"),
             fcf=fcf, fcfy=(fcf / mcap if fcf and mcap else None), roic=roic, roe=g("returnOnEquity"), roa=g("returnOnAssets"),
             gm=g("grossMargins"), om=om, de=(g("debtToEquity") / 100 if g("debtToEquity") is not None else None),
             salesg=g("revenueGrowth"), eps_ttm=g("trailingEps"), eps_next=g("forwardEps"), inst_own=g("heldPercentInstitutions"),
             beta=g("beta"), target=g("targetMeanPrice"), recom=g("recommendationMean"), divy=g("trailingAnnualDividendYield") or 0,
             payout=g("payoutRatio"), bvps=bv, _px=g("currentPrice") or g("regularMarketPrice"), income=g("netIncomeToCommon"), g5=None, inst_trans=None, surprise=None, next_earnings=None)
    if light:  # info only: one request per ticker, used for the whole-market pass
        if s["eps_ttm"] and s["eps_next"] and s["eps_ttm"] > 0:
            s["g5"] = s["eps_next"] / s["eps_ttm"] - 1
        return s
    try:
        ge = tk.growth_estimates
        if ge is not None and "+5y" in ge.index:
            s["g5"] = _f(ge.loc["+5y"].iloc[0])
        if s["g5"] is None and "+1y" in ge.index:
            s["g5"] = _f(ge.loc["+1y"].iloc[0])
    except Exception:
        pass
    try:
        ih = tk.institutional_holders
        if ih is not None and len(ih) and "pctChange" in ih:
            w = ih["pctHeld"].fillna(0) if "pctHeld" in ih else 1
            s["inst_trans"] = _f((ih["pctChange"].fillna(0) * w).sum() / (w.sum() if hasattr(w, "sum") else len(ih)))
    except Exception:
        pass
    try:
        ed = tk.get_earnings_dates(limit=8)
        if ed is not None and len(ed):
            now = pd.Timestamp.now(tz=ed.index.tz)
            fut = ed[ed.index > now]; past = ed[ed.index <= now].dropna(subset=["Reported EPS"]) if "Reported EPS" in ed else ed[ed.index <= now]
            if len(fut): s["next_earnings"] = fut.index.min().strftime("%b %d, %Y")
            if len(past) and "Surprise(%)" in past: s["surprise"] = _f(past["Surprise(%)"].iloc[0]) / 100 if _f(past["Surprise(%)"].iloc[0]) is not None else None
    except Exception:
        pass
    if s["g5"] is None and s["eps_ttm"] and s["eps_next"] and s["eps_ttm"] > 0:
        s["g5"] = s["eps_next"] / s["eps_ttm"] - 1
    return s


def live_fundamentals(tickers=UNIVERSE, workers=4, light=False) -> dict[str, dict]:
    out = {}
    with ThreadPoolExecutor(workers) as ex:
        for t, r in zip(tickers, ex.map(lambda t: _safe(t, light), tickers)):
            if r: out[t] = r
    return out


def _safe(t, light=False):
    try:
        r = _one(t, light)
        return r if r.get("mcap") else None
    except Exception:
        return None


def snapshot_fundamentals() -> dict[str, dict]:
    return json.loads((SNAP / "snapshot_fundamentals.json").read_text())


def load_shortlist() -> dict | None:
    """data/shortlist.json written by scripts/scan_market.py, or None before the first scan."""
    f = SNAP / "shortlist.json"
    return json.loads(f.read_text()) if f.exists() else None


def load_market_ref() -> list[dict] | None:
    f = SNAP / "market_ref.json"
    return json.loads(f.read_text()) if f.exists() else None


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
