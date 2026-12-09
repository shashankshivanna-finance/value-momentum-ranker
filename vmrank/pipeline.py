"""Join prices + fundamentals into scored stock records."""
from __future__ import annotations

import copy

from . import engine


def build(daily: dict, fund: dict, rf: float, erp: float, cfg: engine.Config, ref: list[dict] | None = None) -> list[dict]:
    U = []
    for t, f in fund.items():
        df = daily.get(t)
        if df is None: continue
        tech = engine.technicals(df)
        if not tech: continue
        s = copy.deepcopy(f) | tech
        # Valuation multiples move with price: rescale trailing multiples from the fundamentals' price to the live price
        base = f.get("_px")
        if base:
            k = tech["price"] / base
            for m in ("pe", "fpe", "peg", "pb", "evsales", "evebitda"):
                if engine.ok(s.get(m)): s[m] *= k
            if engine.ok(s.get("fcfy")): s["fcfy"] /= k
            if engine.ok(s.get("mcap")):
                s["ev"] = (s["ev"] - s["mcap"]) + s["mcap"] * k if engine.ok(s.get("ev")) else None
                s["mcap"] *= k
        s["weekly"] = df["Close"].iloc[::-1].iloc[::5].iloc[::-1].tail(104)
        engine.intrinsic_value(s, rf, erp)
        U.append(s)
    return engine.score(U, cfg, ref)
