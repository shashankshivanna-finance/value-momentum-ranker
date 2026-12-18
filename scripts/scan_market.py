"""Whole-market scan: score every liquid US-listed stock and write the top-60 shortlist.

Steps
  1. Listings: every US-listed common stock and ADR from Nasdaq Trader's symbol directory
     (Nasdaq, NYSE, NYSE American, NYSE Arca, Cboe, IEX), excluding ETFs, test issues,
     warrants, units, rights, preferreds, notes and SPAC shells.
  2. Liquidity floor: last price >= $5 and 20-day average dollar volume >= $20M
     (the most liquid MAX_SCAN names are kept if more pass).
  3. Two years of daily prices for those names, and fundamentals from Yahoo (info only,
     cached for 7 days, so daily runs only refresh about a fifth of the market).
  4. Score every name with the Value 50 / Quality 20 / Momentum 30 model, ranked as
     percentiles across the whole scanned market.
  5. Re-fetch full fundamentals (13F holders, earnings surprise, growth estimates) for
     the top candidates, re-score them against the market, and keep the top 60.

Outputs (committed by the GitHub Action, read by the app and the alert watch)
  data/shortlist.json   the 60 names, their scores, and their fundamentals
  data/market_ref.json  the market-wide metric values the app ranks the 60 against
  data/rally_rebound.json  Rally & Rebound lists across the whole scanned market, the regime, and 30 days of history

Run: python scripts/scan_market.py [--size 60] [--max-scan 1500]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vmrank import data, engine, market, pipeline, rally  # noqa: E402
from vmrank.universe import UNIVERSE  # noqa: E402

CACHE = ROOT / ".scan_cache"
FUND_TTL = 7 * 86400


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def get_listings() -> list[str]:
    try:
        df = market.listings()
        log(f"listings: {len(df)} US common stocks / ADRs")
        if len(df) > 2000:
            return df["t"].tolist()
    except Exception as e:  # noqa: BLE001
        log("listings failed:", e)
    prev = data.load_shortlist()
    fallback = sorted(set(UNIVERSE) | set(prev["tickers"] if prev else []))
    log(f"falling back to {len(fallback)} known names")
    return fallback


def fundamentals(tickers: list[str], budget: int) -> dict[str, dict]:
    """Light fundamentals with a 7-day cache. Fetches at most `budget` stale or missing names per run."""
    CACHE.mkdir(exist_ok=True)
    f = CACHE / "fund_light.json"
    cache = json.loads(f.read_text()) if f.exists() else {}
    now = time.time()
    stale = [t for t in tickers if t not in cache or now - cache[t].get("_fetched", 0) > FUND_TTL]
    stale.sort(key=lambda t: cache.get(t, {}).get("_fetched", 0))
    todo = stale[:budget]
    log(f"fundamentals: {len(tickers) - len(stale)} cached, {len(stale)} stale, fetching {len(todo)}")
    for i in range(0, len(todo), 100):
        got = data.live_fundamentals(todo[i:i + 100], workers=4, light=True)
        for t, r in got.items():
            r["_fetched"] = now; cache[t] = r
        log(f"  {min(i + 100, len(todo))}/{len(todo)} fetched ({len(got)} ok)")
        f.write_text(json.dumps(cache))
    return {t: cache[t] for t in tickers if t in cache}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=int(os.environ.get("SHORTLIST_SIZE") or 60))
    ap.add_argument("--max-scan", type=int, default=int(os.environ.get("MAX_SCAN") or 1500))
    ap.add_argument("--fund-budget", type=int, default=int(os.environ.get("FUND_BUDGET") or 1600))
    ap.add_argument("--min-dollar-volume", type=float, default=float(os.environ.get("MIN_DOLLAR_VOLUME") or market.MIN_DOLLAR_VOLUME))
    ap.add_argument("--min-price", type=float, default=market.MIN_PRICE)
    a = ap.parse_args()
    rf, erp = float(os.environ.get("RISK_FREE") or 0.0496), float(os.environ.get("ERP") or 0.0462)
    cfg = engine.Config()

    tickers = get_listings()
    recent = market.download(tickers, period="1mo")
    liq = market.liquid(recent, a.min_price, a.min_dollar_volume)
    log(f"liquidity: {len(recent)} priced, {len(liq)} pass (price >= ${a.min_price:.0f}, 20d $vol >= ${a.min_dollar_volume/1e6:.0f}M)")
    scan = [t for t, _ in liq[:a.max_scan]]
    if len(scan) < 100:
        sys.exit("Too few liquid names priced; Yahoo is probably throttling. Keeping the previous shortlist.")

    daily = market.download(scan, period="2y")
    log(f"2y prices: {len(daily)} of {len(scan)}")
    fund = fundamentals(scan, a.fund_budget)
    U = pipeline.build(daily, fund, rf, erp, cfg)
    U = [s for s in U if engine.ok(s.get("value")) and engine.ok(s.get("quality"))]
    log(f"scored: {len(U)} stocks with prices and fundamentals")
    if len(U) < 100:
        sys.exit("Too few stocks scored. Keeping the previous shortlist.")
    ref = engine.ref_records(U)

    # second pass: full fundamentals (13F holders, earnings surprise, growth estimates) for the leading candidates
    top = [s["t"] for s in U[: a.size * 3]]
    full = data.live_fundamentals(top, workers=4)
    log(f"full fundamentals for top {len(top)}: {len(full)} ok")
    fund2 = {t: full.get(t) or fund[t] for t in top}
    final = pipeline.build({t: daily[t] for t in top}, fund2, rf, erp, cfg, ref=ref)
    short = final[: a.size]

    out = {
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "method": "35% Value / 25% Quality / 20% Momentum / 10% Financial health / 10% Technicals, percentiles across the scanned market",
        "universe": {"listed": len(tickers), "priced": len(recent), "liquid": len(liq), "scanned": len(scan), "scored": len(U),
                     "min_price": a.min_price, "min_dollar_volume": a.min_dollar_volume},
        "tickers": [s["t"] for s in short],
        "rows": [{k: (round(s[k], 2) if isinstance(s.get(k), float) else s.get(k)) for k in
                  ("rank", "t", "name", "sector", "price", "score", "rating", "value", "quality", "momentum", "health", "technical", "risk", "accum", "altman", "piotroski")} for s in short],
        "fundamentals": {s["t"]: fund2[s["t"]] for s in short},
    }
    for i, r in enumerate(out["rows"]): r["rank"] = i + 1
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "shortlist.json").write_text(json.dumps(out, indent=1, default=str))
    (ROOT / "data" / "market_ref.json").write_text(json.dumps(ref, separators=(",", ":")))
    sectors = {}
    for s in short: sectors[s["sector"]] = sectors.get(s["sector"], 0) + 1
    log(f"shortlist: {len(short)} names; sectors {sectors}")
    rally_rebound(U, daily)


def rally_rebound(U: list[dict], daily: dict) -> None:
    """Rally & Rebound lists over every scored stock, the SPY/VIX regime, and 'new today' vs the previous scan."""
    try:
        mkt = market.download(["SPY", "^VIX"], period="2y")
        reg = rally.regime(mkt.get("SPY"), mkt.get("^VIX"))
        rows = rally.classify(U, daily)
        f = ROOT / "data" / "rally_rebound.json"
        prev = json.loads(f.read_text()) if f.exists() else None
        date = max((r["last_date"] for r in rows), default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        hist, new = rally.update_history(prev, rows, date)
        for r in rows:
            r["new"] = [k for k in r["lists"] if r["t"] in new[k]]
        out = {"as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "date": date, "scored": len(U),
               "regime": reg, "rows": rows, "new": new, "history": hist}
        f.write_text(json.dumps(out, indent=0, default=str))
        log(f"rally & rebound: regime {reg['label']}; " + ", ".join(f"{k} {len(v)}" for k, v in hist[-1]["lists"].items())
            + "; new today " + ", ".join(f"{k} {len(v)}" for k, v in new.items()))
    except Exception as e:  # noqa: BLE001  never lose the shortlist over this
        log("rally & rebound failed:", e)


if __name__ == "__main__":
    main()
