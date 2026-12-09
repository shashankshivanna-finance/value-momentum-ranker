"""Alert rules, shared by the app and the scheduled GitHub Action."""
from __future__ import annotations

from . import engine

LABEL = {"zone": "Enters buy zone", "under": "Becomes undervalued", "break": "Breaks resistance", "score": "Overall score exceeds", "det": "Fundamentals deteriorate"}


def test(a: dict, s: dict) -> tuple[bool, str]:
    t, x = a["type"], float(a.get("x") or 0)
    if t == "zone":
        z = s["entries"]["Balanced"]
        return s["in_buy_zone"], f"price {s['price']:.2f}, balanced zone {z['lo']:.2f}–{z['hi']:.2f}"
    if t == "under":
        m = s.get("mos")
        return bool(engine.ok(m) and m * 100 >= x), f"discount {m:.0%} vs {x:.0f}%" if engine.ok(m) else "no intrinsic value"
    if t == "break":
        return s["breakout"], f"price {s['price']:.2f} vs resistance {s['res']:.2f}"
    if t == "score":
        return s["score"] > x, f"score {s['score']:.0f} vs {x:.0f}"
    if t == "det":
        q0 = (a.get("q0") or {}).get(s["t"], s["quality"])
        shrink = engine.ok(s.get("salesg")) and s["salesg"] < 0 and engine.ok(s.get("eps_next")) and engine.ok(s.get("eps_ttm")) and s["eps_next"] < s["eps_ttm"]
        return bool(s["quality"] <= q0 - x or shrink), f"quality {s['quality']:.0f} (was {q0:.0f})" + (", sales and EPS shrinking" if shrink else "")
    return False, "unknown rule"


def evaluate(alerts: list[dict], U: list[dict]) -> list[dict]:
    by = {s["t"]: s for s in U}
    rows = []
    for a in alerts:
        targets = U if a["t"] == "*" else [by[a["t"]]] if a["t"] in by else []
        hit_any = False
        for s in targets:
            hit, detail = test(a, s)
            if a["t"] == "*" and not hit: continue
            hit_any = True
            rows.append({"Status": "Triggered" if hit else "Watching", "Stock": s["t"] + (" (any)" if a["t"] == "*" else ""),
                         "Rule": LABEL[a["type"]] + (f" {a['x']:g}" if a["type"] in ("under", "score", "det") else ""), "Detail": detail,
                         "Created": a.get("created", "")})
        if a["t"] == "*" and not hit_any:
            rows.append({"Status": "Watching", "Stock": "Any stock", "Rule": LABEL[a["type"]] + f" {a['x']:g}", "Detail": "no stock matches yet", "Created": a.get("created", "")})
    return rows
