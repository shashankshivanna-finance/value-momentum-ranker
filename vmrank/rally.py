"""Rally & Rebound: mean-reversion, momentum-leader and volatility-shock lists, plus the market regime.

Rules follow the research write-up approved for the tab:
  A Pullback in an uptrend   close > 200-day MA; RSI(2) <= 10 or 20-day z-score <= -2; Piotroski >= 5,
                             Altman Z >= 1.8 (non-financials), positive free cash flow
  B Deep-value rebound       >= 25% below the 52-week high and below the 200-day MA; RSI(14) under 30 in the
                             last 10 days and the close back above the 10-day MA; Value >= 70, Health >= 60
  C Momentum leader          close > 50-day > 200-day MA, 200-day rising over 20 days; 12-1 return in the top
                             20% of the scanned market; within 10% of the 52-week high; positive FCF and Value
                             not in the bottom 10%. Ranked by 12-1 return / 1-year volatility.
  D Volatility shock         ATR(14)/ATR(100) >= 1.5 or 20-day vol / 1-year vol >= 1.5

Pure functions over pandas frames and plain dicts, so they run in the scan, the app and tests alike.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import _rsi, is_fin, ok

LISTS = {
    "pullback": "Pullback in an uptrend",
    "deep_value": "Deep-value rebound",
    "leader": "Momentum leader",
    "vol_shock": "Volatility shock",
}

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "rally_rebound.json"


def load() -> dict | None:
    """data/rally_rebound.json written by the market scan, or None before the first scan that includes it.

    Lives here rather than in vmrank.data so a hot-reloaded app never depends on a stale copy of that module.
    """
    return json.loads(DATA_FILE.read_text()) if DATA_FILE.exists() else None


# thresholds (one place, so the app's method notes and the scan stay in step)
RSI2_MAX, Z_MAX = 10, -2.0
PIOTROSKI_MIN, ALTMAN_MIN = 5, 1.8
DEEP_DD, RSI14_LOW, DEEP_VALUE_MIN, DEEP_HEALTH_MIN = -0.25, 30, 70, 60
MOM_TOP, NEAR_HIGH, VALUE_FLOOR_PCT = 0.80, -0.10, 0.10
EXT_MA50, EXT_RSI = 0.20, 80
SHOCK = 1.5
CAPITULATION_VOL = 2.0
VIX_CALM, VIX_STRESS, SPY_PANIC_DD = 20, 30, -0.15


def signals(df: pd.DataFrame) -> dict | None:
    """Daily OHLCV (Close, High, Low, Volume) -> the short- and long-horizon signals the lists use. Needs ~260 rows."""
    df = df.dropna(subset=["Close", "High", "Low"])
    if len(df) < 260:
        return None
    C, H, L = df["Close"].to_numpy(float), df["High"].to_numpy(float), df["Low"].to_numpy(float)
    V = df["Volume"].fillna(0).to_numpy(float)
    i = len(C) - 1
    cs = pd.Series(C)
    ma = lambda n: cs.rolling(n).mean().to_numpy()
    ma10, ma50, ma200 = ma(10), ma(50), ma(200)
    sd20 = cs.rolling(20).std().to_numpy(); m20 = ma(20)
    r2, r14 = _rsi(C, 2), _rsi(C, 14)
    tr = np.maximum.reduce([H[1:] - L[1:], abs(H[1:] - C[:-1]), abs(L[1:] - C[:-1])])
    atr14, atr100 = tr[-14:].mean(), tr[-100:].mean()
    lr = np.diff(np.log(C))
    vol20, vol1y = lr[-20:].std() * np.sqrt(252), lr[-252:].std() * np.sqrt(252)
    bw = (4 * sd20 / m20)[-126:]                      # Bollinger bandwidth (±2 SD) over 6 months
    hi52 = H[-252:].max()
    # capitulation: a down close on >= 2x the prior 20-day average volume in the last 3 sessions
    cap = any(C[j] < C[j - 1] and V[j - 21:j - 1].mean() > 0 and V[j] >= CAPITULATION_VOL * V[j - 21:j - 1].mean() for j in range(i - 2, i + 1))
    return dict(
        price=C[i], ma10=ma10[i], ma50=ma50[i], ma200=ma200[i], ma200_rising=bool(ma200[i] > ma200[i - 20]),
        rsi2=r2[i], rsi14=r14[i], rsi14_min10=float(np.nanmin(r14[i - 9:i + 1])),
        z20=(C[i] - m20[i]) / sd20[i] if sd20[i] else 0.0,
        dd52=C[i] / hi52 - 1, mom12_1=C[i - 21] / C[i - 252] - 1, ext50=C[i] / ma50[i] - 1,
        vol1y=vol1y, atr_ratio=atr14 / atr100 if atr100 else 1.0, vol_ratio=vol20 / vol1y if vol1y else 1.0,
        squeeze=bool(bw[-1] <= np.nanmin(bw) * 1.0001), capitulation=bool(cap), turning_up=bool(C[i] > H[i - 1]),
        last_date=str(df.index[-1])[:10],
    )


def _q(vals, q):
    v = [x for x in vals if ok(x)]
    return float(np.quantile(v, q)) if v else None


def classify(U: list[dict], daily: dict) -> list[dict]:
    """U: scored stock records (value, health, piotroski, altman, fcfy, sector, name). Returns one row per stock on any list."""
    sig = {s["t"]: signals(daily[s["t"]]) for s in U if s["t"] in daily}
    sig = {t: g for t, g in sig.items() if g}
    mom_cut = _q([g["mom12_1"] for g in sig.values()], MOM_TOP)
    val_floor = _q([s.get("value") for s in U if s["t"] in sig], VALUE_FLOOR_PCT)
    rows = []
    for s in U:
        g = sig.get(s["t"])
        if not g: continue
        fcf_pos = ok(s.get("fcfy")) and s["fcfy"] > 0
        healthy = (ok(s.get("piotroski")) and s["piotroski"] >= PIOTROSKI_MIN
                   and (is_fin(s) or (ok(s.get("altman")) and s["altman"] >= ALTMAN_MIN)) and fcf_pos)
        on = []
        if g["price"] > g["ma200"] and (g["rsi2"] <= RSI2_MAX or g["z20"] <= Z_MAX) and healthy:
            on.append("pullback")
        if (g["dd52"] <= DEEP_DD and g["price"] < g["ma200"] and g["rsi14_min10"] < RSI14_LOW and g["price"] > g["ma10"]
                and ok(s.get("value")) and s["value"] >= DEEP_VALUE_MIN and ok(s.get("health")) and s["health"] >= DEEP_HEALTH_MIN):
            on.append("deep_value")
        if (g["price"] > g["ma50"] > g["ma200"] and g["ma200_rising"] and mom_cut is not None and g["mom12_1"] >= mom_cut
                and g["dd52"] >= NEAR_HIGH and fcf_pos and ok(s.get("value")) and (val_floor is None or s["value"] > val_floor)):
            on.append("leader")
        if g["atr_ratio"] >= SHOCK or g["vol_ratio"] >= SHOCK:
            on.append("vol_shock")
        if not on: continue
        rows.append({
            "t": s["t"], "name": s.get("name"), "sector": s.get("sector"), "lists": on,
            "flags": [f for f, b in (("capitulation volume", g["capitulation"]), ("turning up", g["turning_up"]), ("squeeze", g["squeeze"]),
                                     ("extended", g["ext50"] >= EXT_MA50 or g["rsi14"] > EXT_RSI),
                                     ("vol shock", "vol_shock" in on)) if b],
            "value": s.get("value"), "quality": s.get("quality"), "health": s.get("health"), "score": s.get("score"),
            "piotroski": s.get("piotroski"), "altman": s.get("altman"), "fcfy": s.get("fcfy"),
            "mom_adj": g["mom12_1"] / g["vol1y"] if g["vol1y"] else None,
        } | {k: (round(float(v), 4) if isinstance(v, (float, np.floating)) else v) for k, v in g.items()})
    return rows


def regime(spy: pd.DataFrame | None, vix: pd.DataFrame | None) -> dict:
    """Market regime from SPY vs its 200-day MA and drawdown, and the VIX level."""
    out = {"label": "Unknown", "spy": None, "spy_ma200": None, "spy_dd": None, "vix": None}
    if spy is not None and len(spy.dropna(subset=["Close"])) >= 200:
        c = spy["Close"].dropna()
        out |= {"spy": float(c.iloc[-1]), "spy_ma200": float(c.tail(200).mean()), "spy_dd": float(c.iloc[-1] / c.tail(252).max() - 1)}
    if vix is not None and len(vix.dropna(subset=["Close"])):
        out["vix"] = float(vix["Close"].dropna().iloc[-1])
    v, p, m, dd = out["vix"], out["spy"], out["spy_ma200"], out["spy_dd"]
    if v is None and p is None:
        return out
    if (v is not None and v > VIX_STRESS) or (dd is not None and dd <= SPY_PANIC_DD):
        out["label"] = "Panic / rebound"
        out["advice"] = "Momentum has crash risk here: beaten-down, cheaper names tend to lead the rebound. Lean on the rebound lists and keep momentum positions small."
    elif (p is not None and p < m) or (v is not None and v >= VIX_CALM):
        out["label"] = "Caution"
        out["advice"] = "Mixed signals: balance momentum leaders with quality pullbacks and size positions down."
    else:
        out["label"] = "Rally"
        out["advice"] = "Trend and calm volatility favour momentum: lead with the momentum leaders and use value as a guardrail, not the driver."
    return out


def update_history(prev: dict | None, rows: list[dict], date: str, keep: int = 30) -> tuple[list[dict], dict[str, list[str]]]:
    """Append today's list membership to the history (replacing a same-day entry) and return (history, new-today by list)."""
    hist = [h for h in (prev or {}).get("history", []) if h["date"] != date]
    today = {k: sorted(r["t"] for r in rows if k in r["lists"]) for k in LISTS}
    before = hist[-1]["lists"] if hist else None
    new = {k: [t for t in v if before is not None and t not in before.get(k, [])] for k, v in today.items()}
    hist = (hist + [{"date": date, "lists": today}])[-keep:]
    return hist, new
