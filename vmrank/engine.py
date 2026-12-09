"""Value + Momentum engine: technicals, intrinsic value, scores, entry/stop plan, thesis, backtest.

Pure functions over plain dicts / pandas objects so they can be tested without Streamlit.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

TG = 0.03  # terminal growth

# Valuation method by ticker (sector-matched; proxies where free data is insufficient)
EXCESS_RETURNS = {"GS", "C", "JPM", "BAC", "WFC", "MS", "AXP", "BRK-B"}
ENERGY = {"XOM", "CVX", "COP"}
PHARMA = {"LLY", "JNJ", "MRK", "ABBV", "PFE"}
CONGLOM = {"GOOG", "AMZN", "MSFT", "GE", "HON"}
EQUITY_DCF = {"DE", "NEE"}


@dataclass
class Config:
    wV: float = 35   # Value
    wQ: float = 25   # Quality
    wM: float = 20   # Momentum
    wH: float = 10   # Financial health
    wT: float = 10   # Technical setup
    exceptional: float = 90
    strong: float = 80
    buy: float = 70
    watch: float = 60
    sector_neutral: bool = False


RATINGS = ["Exceptional", "Strong Buy", "Buy", "Watchlist", "Avoid"]
# (key, label, direction, missing-data rule). "loss": a loss-maker scores 0; "finskip": not used for banks/insurers; "skip": ignored if missing
VALUE_METRICS = [("pe", "P/E", -1, "loss"), ("peg", "PEG", -1, "loss"), ("pb", "P/B", -1, "skip"),
                 ("evebitda", "EV/EBITDA", -1, "finskip"), ("fcfy", "FCF yield", 1, "loss")]
QUALITY_METRICS = [("roe", "ROE", 1, "skip"), ("roic", "ROIC", 1, "skip"), ("roa", "ROA", 1, "finskip"),
                   ("om_std", "Operating-margin stability (std dev, 4 yrs)", -1, "skip")]
HEALTH_METRICS = [("altman", "Altman Z-Score", 1, "finskip"), ("piotroski", "Piotroski F-Score (0-9)", 1, "skip"),
                  ("de", "Debt/Equity", -1, "finskip"), ("int_cov", "Interest coverage (EBIT ÷ interest)", 1, "finskip")]
MOM_W = {"r6m": 1, "r12m": 1, "rs": 1}
TECH_W = {"rsi": 1, "above50": 1, "above200": 1, "cross": 1, "sr": 1}
PCT_KEYS = {"roic", "roe", "roa", "gm", "om", "fcfy", "om_std", "vol1y", "mdd1y", "cfo_growth", "fcf_conv"}
POSITIVE_ONLY = {"pe", "peg", "pb", "evebitda", "fpe", "evsales"}   # multiples: a non-positive value means losses


def ok(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def is_fin(s) -> bool:
    return s.get("sector") == "Financial"


# ---------------------------------------------------------------- technicals
def _rsi(c: np.ndarray, n: int = 14) -> np.ndarray:
    out = np.full(len(c), np.nan)
    d = np.diff(c)
    g = np.maximum(d, 0)[:n].mean(); l = np.maximum(-d, 0)[:n].mean()
    out[n] = 100 - 100 / (1 + g / l) if l else 100
    for i in range(n + 1, len(c)):
        dd = c[i] - c[i - 1]
        g = (g * (n - 1) + max(dd, 0)) / n; l = (l * (n - 1) + max(-dd, 0)) / n
        out[i] = 100 - 100 / (1 + g / l) if l else 100
    return out


def technicals(df: pd.DataFrame) -> dict | None:
    """df: daily OHLCV with columns Close, High, Low, Volume (index = dates). Needs ~260+ rows."""
    df = df.dropna(subset=["Close", "High", "Low"])
    if len(df) < 260:
        return None
    C, H, L = df["Close"].to_numpy(float), df["High"].to_numpy(float), df["Low"].to_numpy(float)
    V = df["Volume"].fillna(0).to_numpy(float)
    n = len(C); i = n - 1; p = C[i]
    ma50s = pd.Series(C).rolling(50).mean().to_numpy(); ma200s = pd.Series(C).rolling(200).mean().to_numpy()
    ma50, ma200 = ma50s[i], ma200s[i]
    cross = cross_ago = None
    for j in range(i, 200, -1):
        if (ma50s[j] > ma200s[j]) != (ma50s[j - 1] > ma200s[j - 1]):
            cross = "golden" if ma50s[j] > ma200s[j] else "death"; cross_ago = i - j; break
    R = _rsi(C)
    ret = lambda k: C[i] / C[i - k] - 1 if i - k >= 0 else None
    tr = np.maximum.reduce([H[1:] - L[1:], abs(H[1:] - C[:-1]), abs(L[1:] - C[:-1])])
    atr = tr[-14:].mean()
    v20, v100 = V[-20:].mean(), V[-100:].mean()
    rng = range(n - 50, n)
    up = sum(V[j] for j in rng if C[j] > C[j - 1]); dn = sum(V[j] for j in rng if C[j] < C[j - 1])
    lows, highs = [], []
    for j in range(max(5, n - 250), n - 5):
        if L[j] == L[j - 5:j + 6].min(): lows.append((j, L[j]))
        if H[j] == H[j - 5:j + 6].max(): highs.append((j, H[j]))
    w = slice(n - 252, n)
    hi52, lo52 = H[w].max(), L[w].min()
    jhi = n - 252 + int(H[w].argmax()); jlo = n - 252 + int(L[w].argmin())
    r_ = hi52 - lo52
    if jhi > jlo:
        fib = {"38.2%": hi52 - .382 * r_, "50%": hi52 - .5 * r_, "61.8%": hi52 - .618 * r_}
    else:
        fib = {"38.2%": lo52 + .382 * r_, "50%": lo52 + .5 * r_, "61.8%": lo52 + .618 * r_}
    bins = np.zeros(30); bw = (hi52 - lo52) / 30 or 1
    for j in range(n - 252, n):
        bins[min(29, max(0, int((C[j] - lo52) / bw)))] += V[j]
    poc = lo52 + (bins.argmax() + .5) * bw
    hvn = [lo52 + (k + .5) * bw for k in np.argsort(-bins)[:5]]
    rets = np.diff(np.log(C[-253:]))
    vol1y = float(rets.std() * np.sqrt(252))
    c1 = C[-252:]; mdd1y = float((c1 / np.maximum.accumulate(c1) - 1).min())
    prior = [h for j, h in highs if n - 120 <= j < n - 10]
    res = max(prior) if prior else H[n - 120:n - 10].max()
    return dict(price=p, ma50=ma50, ma200=ma200, cross=cross, cross_ago=cross_ago, rsi=R[i], rsi20=R[i - 20],
                r1m=ret(21), r3m=ret(63), r6m=ret(126), r9m=ret(189), r12m=ret(252), atr=atr,
                vol_trend=v20 / v100 if v100 else 1, udv=up / dn if dn else 2, hi52=hi52, lo52=lo52,
                swing_lows=sorted({round(x, 2) for _, x in lows if x < p}, reverse=True)[:6],
                swing_highs=sorted({round(x, 2) for _, x in highs if x > p})[:4],
                fib=fib, fib_dir="up" if jhi > jlo else "down", poc=poc, vol1y=vol1y, mdd1y=mdd1y, hvn=hvn, res=res, breakout=bool(p > res),
                last_date=str(df.index[-1])[:10])


# ---------------------------------------------------------------- intrinsic value
def intrinsic_value(s: dict, rf: float, erp: float) -> None:
    t = s["t"]
    beta = s.get("beta") if ok(s.get("beta")) else 1.0
    b = max(0.8, min(1.8, beta)); ke = rf + b * erp
    mcap, ev, shares = s.get("mcap"), s.get("ev"), s.get("shares")
    growth = [x for x in (s.get("g5"), s.get("salesg")) if ok(x)]
    gr = max(-0.05, min(0.25, sum(growth) / len(growth))) if growth else 0.05
    s["ke"], s["growth"] = ke, gr
    iv, method, note = None, "FCF DCF", ""
    if t in PHARMA: method = "FCF DCF (rNPV proxy)"
    if t in CONGLOM: method = "FCF DCF (SOTP proxy)"
    if t in EXCESS_RETURNS and ok(s.get("bvps")) and ok(s.get("roe")):
        bv, e = s["bvps"], s["roe"]; payout = s.get("payout") if ok(s.get("payout")) else .3
        pv, B = 0.0, bv
        for y in range(1, 11):
            pv += (e - ke) * B / (1 + ke) ** y
            B *= 1 + e * (1 - payout); e -= (e - ke) / 10
        iv = bv + pv; method = "Excess Returns (financials)"
        note = f"Book {bv:.2f}/sh + PV of (ROE {s['roe']*100:.1f}% − Ke {ke*100:.1f}%) excess returns fading over 10 yrs"
    elif t in ENERGY and ok(s.get("evebitda")) and ok(ev) and ok(mcap) and ok(shares):
        ebitda = ev / s["evebitda"]
        iv = (ebitda * 6.5 - (ev - mcap)) / shares; method = "EV/EBITDA cross-check (EV/DACF proxy)"
        note = f"EBITDA × 6.5x mid-cycle multiple, less net debt (current {s['evebitda']:.1f}x). DACF needs cash-flow detail free data lacks."
    fcf = s.get("fcf")
    if not ok(fcf) or fcf <= 0:
        fcf = s["income"] * 0.85 if ok(s.get("income")) and s["income"] > 0 else None
    if iv is None and t not in EQUITY_DCF and ok(fcf) and ok(shares):
        netdebt = (ev - mcap) if ok(ev) and ok(mcap) else 0
        pv, F = 0.0, fcf
        for y in range(1, 11):
            gy = gr if y <= 5 else gr - (gr - TG) * (y - 5) / 5
            F *= 1 + gy; pv += F / (1 + ke) ** y
        tv = F * (1 + TG) / (ke - TG) / (1 + ke) ** 10
        iv = (pv + tv - netdebt) / shares
        note = f"FCF {fcf/1e9:.1f}B growing {gr*100:.1f}%/yr for 5 yrs, fading to {TG*100:.0f}%; Ke {ke*100:.1f}% (β {b:.2f})"
    if iv is None or iv <= 0 or t in EQUITY_DCF:
        en = s.get("eps_next")
        if ok(en) and en > 0:
            pv, E = 0.0, en / (1 + gr)
            for y in range(1, 11):
                gy = gr if y <= 5 else gr - (gr - TG) * (y - 5) / 5
                E *= 1 + gy; pv += 0.8 * E / (1 + ke) ** y
            iv = pv + 0.8 * E * (1 + TG) / (ke - TG) / (1 + ke) ** 10
            method = "Equity earnings DCF"
            note = (f"Forward EPS {en:.2f} at 80% cash conversion, growing {gr*100:.1f}% fading to {TG*100:.0f}%; Ke {ke*100:.1f}%. "
                    "Used because firm-level FCF/net debt is distorted (captive finance, utility capex or negative FCF).")
        else:
            iv, method, note = None, "n/m", "No positive forward earnings or FCF to value."
    s["iv"], s["iv_method"], s["iv_note"] = iv, method, note


# ---------------------------------------------------------------- scoring
def pct(vals, v, d=1):
    a = [x for x in vals if ok(x)]
    if not ok(v) or not a: return None
    lo = sum(1 for x in a if (x < v if d > 0 else x > v)); eq = sum(1 for x in a if x == v)
    return 100 * (lo + 0.5 * eq) / len(a)


def _avg(a):
    v = [x for x in a if ok(x)]
    return sum(v) / len(v) if v else None


def _wavg(pairs):
    s = w = 0.0
    for v, k in pairs:
        if ok(v): s += v * k; w += k
    return s / w if w else None


def _metric_score(s, metrics, peers, detail):
    parts = []
    for k, label, d, miss in metrics:
        v = s.get(k)
        if k in POSITIVE_ONLY and ok(v) and v <= 0: v = None
        if not ok(v):
            if miss == "loss": p = 0
            elif miss == "finskip" and is_fin(s):
                detail.append(dict(k=k, label=label, v=None, p=None, note="not meaningful for financials")); continue
            else:
                detail.append(dict(k=k, label=label, v=None, p=None, note="no data")); continue
        else:
            vals = []
            for x in peers:
                y = x.get(k)
                if k in POSITIVE_ONLY and ok(y) and y <= 0: y = None
                vals.append(y)
            p = pct(vals, v, d)
        detail.append(dict(k=k, label=label, v=s.get(k), p=p))
        parts.append(p)
    return _avg(parts)


REF_FIELDS = ("t", "sector", "current_ratio", "vol1y", "mdd1y", "fcf_conv", "cfo_growth", "pe", "fpe", "peg", "pb", "evebitda", "evsales", "fcfy", "roic", "roe", "roa", "gm", "om", "om_std", "de",
              "altman", "piotroski", "int_cov",
              "inst_trans", "udv", "vol_trend", "surprise", "rev_proxy", "rs_raw", "r3m", "r6m", "r12m", "beta", "atr_pct", "dd")


def ref_records(U: list[dict]) -> list[dict]:
    """Compact copy of the fields percentiles are computed from, so a small list can be ranked against the whole market."""
    def r(v):
        return round(float(v), 5) if ok(v) else (v if isinstance(v, str) else None)
    return [{k: r(s.get(k)) for k in REF_FIELDS} for s in U]


def score(U: list[dict], cfg: Config, ref: list[dict] | None = None) -> list[dict]:
    """Score U. Percentiles are taken against `ref` (e.g. the whole scanned market) when given, else against U itself.

    Final score = 35% Value + 25% Quality + 20% Momentum + 10% Financial health + 10% Technical setup (weights in cfg).
    Accumulation and the 0-100 risk score (100 = safest) are computed alongside but are not part of the rank.
    """
    U = [s for s in U if s.get("price")]
    for s in U:
        s["rs_raw"] = 0.4 * s["r3m"] + 0.2 * s["r6m"] + 0.2 * s["r9m"] + 0.2 * s["r12m"]
        s["rev_proxy"] = s["eps_next"] / s["eps_ttm"] - 1 if ok(s.get("eps_ttm")) and s["eps_ttm"] > 0 and ok(s.get("eps_next")) else None
        s["atr_pct"] = s["atr"] / s["price"]; s["dd"] = s["price"] / s["hi52"] - 1
    R = ref if ref else U
    col = lambda k: [x.get(k) for x in R]
    for s in U:
        vd, qd, hd = [], [], []
        vu = _metric_score(s, VALUE_METRICS, R, vd); qu = _metric_score(s, QUALITY_METRICS, R, qd); hu = _metric_score(s, HEALTH_METRICS, R, hd)
        peers = [x for x in R if x["sector"] == s["sector"]]
        if cfg.sector_neutral and len(peers) >= 4:
            s["value"] = _avg([vu, _metric_score(s, VALUE_METRICS, peers, [])]); s["quality"] = _avg([qu, _metric_score(s, QUALITY_METRICS, peers, [])])
            s["health"] = _avg([hu, _metric_score(s, HEALTH_METRICS, peers, [])])
        else:
            s["value"], s["quality"], s["health"] = vu, qu, hu
        s["v_detail"], s["q_detail"], s["h_detail"] = vd, qd, hd
        # momentum: 6-month return, 12-month return, RS rating (equal weights)
        s["rs"] = max(1, round(pct(col("rs_raw"), s["rs_raw"]) * 0.99))
        md = {"r6m": ("6-month return", s["r6m"], pct(col("r6m"), s["r6m"])),
              "r12m": ("12-month return", s["r12m"], pct(col("r12m"), s["r12m"])),
              "rs": ("Relative Strength rating (1-99)", s["rs"], s["rs"])}
        s["momentum"] = _wavg([(v[2], MOM_W[k]) for k, v in md.items()]); s["m_detail"] = md
        # technical setup: RSI, 50/200-day MAs, cross, support/resistance
        if s["ma50"] > s["ma200"]: cs = 100 if s["cross"] == "golden" and s["cross_ago"] <= 60 else 80
        else: cs = 0 if s["cross"] == "death" and s["cross_ago"] <= 60 else 20
        r = s["rsi"]
        lvl = 10 if r < 30 else 10 + (r - 30) * 2.5 if r < 50 else 60 + (r - 50) * 2 if r <= 70 else 100 - (r - 70) * 4 if r <= 80 else 55
        rsi_s = 0.5 * lvl + 0.5 * max(0, min(100, 50 + (r - s["rsi20"]) * 2.5))
        sup = s["swing_lows"][0] if s["swing_lows"] else s["lo52"]
        if s["breakout"]:
            sr, sr_txt = 100, f"broke resistance {s['res']:.2f}"
        else:
            room = (s["res"] - s["price"]) / max(s["res"] - sup, 1e-9)
            sr, sr_txt = max(0, min(90, 90 * room)), f"support {sup:.2f} · resistance {s['res']:.2f}"
        cross_txt = f"{s['cross']} cross {s['cross_ago']}d ago" if s["cross"] else ("50 above 200" if s["ma50"] > s["ma200"] else "50 below 200")
        td = {"rsi": ("RSI(14) level and 20-day trend", f"{r:.0f} (was {s['rsi20']:.0f})", rsi_s),
              "above50": ("Price vs 50-day MA", s["price"] / s["ma50"] - 1, 100 if s["price"] > s["ma50"] else 0),
              "above200": ("Price vs 200-day MA", s["price"] / s["ma200"] - 1, 100 if s["price"] > s["ma200"] else 0),
              "cross": ("50/200-day cross", cross_txt, cs),
              "sr": ("Support / resistance (room to resistance, breakout = 100)", sr_txt, sr)}
        s["technical"] = _wavg([(v[2], TECH_W[k]) for k, v in td.items()]); s["t_detail"] = td
        # institutional accumulation (shown, not ranked)
        rel = 100 if s["breakout"] else max(0, min(90, 100 * (1 - (s["res"] - s["price"]) / (3 * s["atr"]))))
        vt = pct(col("vol_trend"), s["vol_trend"]); vt = vt * (1 if (s.get("r1m") or 0) > 0 else 0.5) if vt is not None else None
        ad = [("Institutional ownership change (13F, top holders)", s.get("inst_trans"), pct(col("inst_trans"), s.get("inst_trans")), 35),
              ("Up-volume / down-volume, 50 days", s["udv"], pct(col("udv"), s["udv"]), 15),
              ("20-day vs 100-day volume", s["vol_trend"], vt, 10),
              (f"Breaking resistance ({s['res']:.2f})", "yes" if s["breakout"] else "no", rel, 20),
              ("Last EPS surprise", s.get("surprise"), pct(col("surprise"), s.get("surprise")), 10),
              ("Forward EPS vs trailing (revision proxy)", s["rev_proxy"], pct(col("rev_proxy"), s["rev_proxy"]), 10)]
        s["accum"] = _wavg([(a[2], a[3]) for a in ad]); s["a_detail"] = ad
        # risk score (0-100, 100 = safest): shown and used for position sizing, not part of the rank
        nf = [x for x in R if not is_fin(x)]
        fr = [("Debt/Equity", s.get("de"), None if is_fin(s) else pct([x.get("de") for x in nf], s.get("de"), -1)),
              ("Interest coverage", s.get("int_cov"), None if is_fin(s) else pct([x.get("int_cov") for x in nf], s.get("int_cov"), 1)),
              ("Current ratio", s.get("current_ratio"), None if is_fin(s) else pct([x.get("current_ratio") for x in nf], s.get("current_ratio"), 1))]
        bq = [("ROIC", s.get("roic"), pct(col("roic"), s.get("roic"), 1)), ("ROA", s.get("roa"), None if is_fin(s) else pct(col("roa"), s.get("roa"), 1)),
              ("Operating-margin stability (std dev)", s.get("om_std"), pct(col("om_std"), s.get("om_std"), -1))]
        pr = [("Beta", s.get("beta"), pct(col("beta"), s.get("beta"), -1)), ("Volatility (1-yr, annualised)", s.get("vol1y"), pct(col("vol1y"), s.get("vol1y"), -1)),
              ("Max drawdown (1 yr)", s.get("mdd1y"), pct(col("mdd1y"), s.get("mdd1y"), 1))]
        eq = [("FCF conversion (FCF ÷ net income)", s.get("fcf_conv"), pct(col("fcf_conv"), s.get("fcf_conv"), 1)),
              ("Operating cash-flow growth (yr/yr)", s.get("cfo_growth"), pct(col("cfo_growth"), s.get("cfo_growth"), 1))]
        rk = {"Financial risk (40%)": (fr, 40), "Business quality (30%)": (bq, 30), "Price risk (15%)": (pr, 15), "Earnings quality (15%)": (eq, 15)}
        s["r_detail"] = {k: (rows, _avg([r[2] for r in rows]), w) for k, (rows, w) in rk.items()}
        s["risk"] = _wavg([(v[1], v[2]) for v in s["r_detail"].values()])
        parts = [(s["value"], cfg.wV), (s["quality"], cfg.wQ), (s["momentum"], cfg.wM), (s["health"], cfg.wH), (s["technical"], cfg.wT)]
        s["score"] = _wavg(parts) or 0   # a pillar with no data drops out and the others are re-weighted
        s["rating"] = ("Exceptional" if s["score"] >= cfg.exceptional else "Strong Buy" if s["score"] >= cfg.strong else
                       "Buy" if s["score"] >= cfg.buy else "Watchlist" if s["score"] >= cfg.watch else "Avoid")
        s["mos"] = 1 - s["price"] / s["iv"] if ok(s.get("iv")) else None
        plan(s)
    U.sort(key=lambda x: -x["score"])
    for k, s in enumerate(U): s["rank"] = k + 1
    return U


# ---------------------------------------------------------------- entry / stop engine
def plan(s: dict) -> None:
    p, a = s["price"], s["atr"]
    L = [(x, "Swing low / support") for x in s["swing_lows"]]
    L += [(v, f"Fib {k} " + ("retracement" if s["fib_dir"] == "up" else "of down-swing")) for k, v in s["fib"].items()]
    L += [(s["ma50"], "50-day MA"), (s["ma200"], "200-day MA"), (s["poc"], "Volume-profile POC")]
    L += [(h, "High-volume node") for h in s["hvn"]] + [(s["lo52"], "52-week low")]
    below = sorted([x for x in L if x[0] < p * 0.995], key=lambda x: -x[0])

    def pick(depth, lo, hi, prefer):
        c = [x for x in below if p - hi * a <= x[0] <= p - lo * a]
        if not c: return p - depth * a, f"ATR band ({depth}× ATR)"
        tgt = p - depth * a
        c.sort(key=lambda x: abs(x[0] - tgt) - (a if any(w in x[1] for w in prefer) else 0))
        lvl = c[0][0]
        confl = list(dict.fromkeys(x[1] for x in below if abs(x[0] - lvl) < 0.35 * a))
        return lvl, " + ".join(confl)

    near = next((x for x in below if x[0] >= p - a), None)
    ag = (near[0], p, "Nearest support " + near[1]) if near else (p - 0.5 * a, p, "Within ½ ATR of last price")
    bl, bb = pick(1.5, 0.75, 3, ("50-day", "Fib 38", "Swing"))
    cl, cb = pick(3.5, 2.25, 6, ("200-day", "61.8", "POC", "Swing"))
    s["entries"] = {"Aggressive": dict(lo=ag[0], hi=ag[1], basis=ag[2]),
                    "Balanced": dict(lo=bl - .35 * a, hi=bl + .35 * a, basis=bb),
                    "Conservative": dict(lo=cl - .35 * a, hi=cl + .35 * a, basis=cb)}
    E = bl
    lows = [x for x in s["swing_lows"] if x < E - 0.3 * a]
    tight = max(E - a, (lows[0] if lows else -1) - 0.1 * a)
    nl = next((x for x in lows if x < E - 1.5 * a), None)
    normal = nl - 0.25 * a if nl is not None and nl > E - 3 * a else E - 2 * a
    wl = next((x for x in reversed(lows) if E - 4.5 * a <= x < E - 2.5 * a), None)
    wide = wl - 0.25 * a if wl is not None else E - 3 * a
    s["stops"] = {"Tight": dict(v=min(tight, E - 0.5 * a), basis="Below nearest swing low" if lows and lows[0] - 0.1 * a >= E - a else "1× ATR"),
                  "Normal": dict(v=normal, basis="Below next swing low (−¼ ATR)" if nl is not None and nl > E - 3 * a else "2× ATR"),
                  "Wide": dict(v=wide, basis="Below major swing low (−¼ ATR)" if wl is not None else "3× ATR")}
    res_above = next((h for h in s.get("swing_highs", []) if h > E * 1.03), None)
    cap = max(s["hi52"], s.get("target") or 0)
    iv = s.get("iv")
    if ok(iv) and iv > E * 1.05:
        s["tp"] = min(iv, cap)
        s["tp_basis"] = "Intrinsic value" if iv <= cap else "Intrinsic value, capped at " + ("52-week high" if cap == s["hi52"] else "analyst target")
    else:
        s["tp"] = res_above or s["hi52"]; s["tp_basis"] = "Next resistance" if res_above else "52-week high"
    s["entry"] = E
    s["rr"] = max(0.0, (s["tp"] - E) / (E - s["stops"]["Normal"]["v"]))
    s["in_buy_zone"] = bool(s["stops"]["Normal"]["v"] <= p <= s["entries"]["Balanced"]["hi"] + 0.5 * a)


def stop_for(s, e):
    d = s["entry"] - s["stops"]["Normal"]["v"]
    return min(s["stops"]["Normal"]["v"], e - d)


# ---------------------------------------------------------------- thesis
def _p(x): return "n/a" if not ok(x) else f"{x*100:.1f}%"
def _f(x, d=1): return "n/a" if not ok(x) else f"{x:,.{d}f}"


def thesis(s: dict, U: list[dict]) -> dict:
    sect = [x for x in U if x["sector"] == s["sector"]]
    def med(a):
        v = sorted(x for x in a if ok(x)); return v[len(v) // 2] if v else None
    sm3 = med([x["r3m"] for x in sect]); smpe = med([x["fpe"] if ok(x.get("fpe")) and x["fpe"] > 0 else None for x in sect])
    mos = s.get("mos"); under = ok(mos) and mos > 0.1; over = ok(mos) and mos < -0.2
    top = sorted([d for d in s["v_detail"] + s["q_detail"] + s["h_detail"] if d["p"] is not None], key=lambda d: -d["p"])[:3]
    f0 = lambda x: "–" if not ok(x) else f"{x:.0f}"
    why = [f"Overall {s['score']:.0f}/100 ({s['rating']}): value {f0(s['value'])}, quality {f0(s['quality'])}, momentum {f0(s['momentum'])}, "
           f"financial health {f0(s['health'])}, technicals {f0(s['technical'])}."]
    if top:
        why.append("Strongest ranks in the universe: " + "; ".join(
            f"{d['label']} {_p(d['v']) if d['k'] in PCT_KEYS else _f(d['v'], 2)} ({d['p']:.0f}th pct)" for d in top) + ".")
    if ok(s.get("roic")) and s["roic"] > s["ke"]: why.append(f"ROIC {_p(s['roic'])} exceeds its {_p(s['ke'])} cost of equity, so growth creates value.")
    if ok(s.get("piotroski")) and s["piotroski"] >= 7: why.append(f"Piotroski F-Score {s['piotroski']:.0f}/9: improving profitability, liquidity and efficiency.")
    if ok(s.get("altman")) and not is_fin(s) and s["altman"] > 3: why.append(f"Altman Z-Score {s['altman']:.1f}: comfortably in the safe zone (above 3).")
    if ok(s.get("g5")) and s["g5"] > 0.12: why.append(f"Expected EPS growth of {_p(s['g5'])} a year.")
    mis = []
    if under: mis.append(f"Trades {_p(mos)} below the model's intrinsic value of {_f(s['iv'], 2)} ({s['iv_method']}).")
    if ok(s.get("peg")) and 0 < s["peg"] < 1: mis.append(f"PEG of {s['peg']:.2f}: the multiple is not paying for the expected growth.")
    if ok(s.get("fpe")) and s["fpe"] > 0 and smpe and s["fpe"] < smpe * 0.85: mis.append(f"Forward P/E {s['fpe']:.1f} vs {smpe:.1f} sector median.")
    if sm3 is not None and s["r3m"] < sm3 - 0.08 and s["quality"] > 55:
        mis.append(f"Down {_p(-s['r3m'])} over 3 months, {_p(sm3 - s['r3m'])} worse than its sector, without a matching drop in quality.")
    if ok(s.get("inst_trans")) and s["inst_trans"] > 0.01: mis.append(f"Top institutions added {_p(s['inst_trans'])} to holdings last quarter.")
    if not mis:
        mis.append(f"The model sees no mispricing: price is {_p(-mos)} above intrinsic value, so the case rests on growth beating expectations." if over
                   else "No clear mispricing signal: the price sits close to the model value.")
    risk = []
    if over: risk.append(f"Valuation: {_p(s['price'] / s['iv'] - 1)} above modelled intrinsic value.")
    if ok(s.get("fpe")) and s["fpe"] > 40: risk.append(f"High expectations: forward P/E {s['fpe']:.1f}.")
    if ok(s.get("altman")) and not is_fin(s) and s["altman"] < 1.8: risk.append(f"Altman Z-Score {s['altman']:.1f}: in the distress zone (below 1.8).")
    elif ok(s.get("altman")) and not is_fin(s) and s["altman"] < 3: risk.append(f"Altman Z-Score {s['altman']:.1f}: grey zone (1.8-3).")
    if ok(s.get("piotroski")) and s["piotroski"] <= 3: risk.append(f"Piotroski F-Score {s['piotroski']:.0f}/9: weak or deteriorating fundamentals.")
    if ok(s.get("int_cov")) and not is_fin(s) and s["int_cov"] < 3: risk.append(f"Interest coverage only {s['int_cov']:.1f}x.")
    if not is_fin(s) and ok(s.get("de")) and s["de"] > 1: risk.append(f"Leverage: debt/equity {s['de']:.2f}.")
    if ok(s.get("beta")) and s["beta"] > 1.5: risk.append(f"High beta ({s['beta']:.2f}): expect larger swings than the market.")
    if s["price"] < s["ma200"]: risk.append(f"Below its 200-day average ({s['ma200']:.2f}): the long-term trend is down.")
    if s["cross"] == "death" and s["cross_ago"] < 90: risk.append(f"Death cross {s['cross_ago']} trading days ago.")
    if ok(s.get("surprise")) and s["surprise"] < 0: risk.append(f"Missed EPS estimates last quarter by {_p(-s['surprise'])}.")
    if "proxy" in s["iv_method"]: risk.append(f"Valuation caveat: {s['iv_method']}; the preferred method needs data free sources don't carry.")
    if s["t"] == "HON": risk.append("Recent portfolio separation distorts trailing figures; treat the valuation as low-confidence.")
    if not risk: risk.append("Market risk; no single stock-specific red flag in the data.")
    cat = []
    if s.get("next_earnings"): cat.append(f"Next earnings: {s['next_earnings']}.")
    if s["ma50"] < s["ma200"] and s["ma50"] / s["ma200"] > 0.97 and s["price"] > s["ma50"]:
        cat.append("A golden cross is close: the 50-day is within 3% of the 200-day and price is above both.")
    cat.append(f"Just broke resistance at {s['res']:.2f}." if s["breakout"] else f"A close above {s['res']:.2f} would break resistance.")
    if ok(s.get("target")): cat.append(f"Analyst mean target {s['target']:.2f} ({_p(s['target'] / s['price'] - 1)} vs today)" +
                                       (f", recommendation {s['recom']:.2f} on a 1 (buy) to 5 (sell) scale." if ok(s.get("recom")) else "."))
    hi, lo = s["rsi"] > 65, s["rsi"] < 35; r = f"{s['rsi']:.0f}"
    p, m50, m200 = s["price"], s["ma50"], s["ma200"]
    tech = ("Uptrend: above both the 50-day and 200-day averages. " if p > m50 and p > m200 else
            "Pullback inside a long-term uptrend: below the 50-day, above the 200-day. " if p > m200 else
            "Attempting a turn: back above the 50-day but still under the 200-day. " if p > m50 else
            "Downtrend: below both the 50-day and 200-day averages. ") + f"RS rating {s['rs']}. "
    if hi and under: tech += f"RSI {r} is high, but on an undervalued business that reads as momentum confirming a re-rating; pullbacks toward the balanced entry are more likely to be bought than sold."
    elif hi and over: tech += f"RSI {r} is high on a stock already above fair value: momentum is running ahead of value, so the risk is mean reversion rather than continuation."
    elif hi: tech += f"RSI {r} is elevated; with valuation near fair value, wait for a pause before adding."
    elif lo and under: tech += f"RSI {r} is oversold on an undervalued business: a value setup, but wait for a base or a reclaim of the 50-day before committing size."
    elif lo and over: tech += f"RSI {r} is oversold, but the stock is still above fair value: this can keep falling, so oversold is not a reason to buy."
    else: tech += f"RSI {r} is neutral, {'rising' if s['rsi'] > s['rsi20'] else 'falling'} over 20 days."
    tech += f" 52-week range {s['lo52']:.2f} to {s['hi52']:.2f}; {_p(-s['dd'])} below the high."
    fund = (f"Revenue growth {_p(s.get('salesg'))}, operating margin {_p(s.get('om'))}, ROIC {_p(s.get('roic'))}. "
            f"Forward EPS {_f(s.get('eps_next'), 2)} vs trailing {_f(s.get('eps_ttm'), 2)}; growth assumption {_p(s.get('growth'))}. " +
            (f"Intrinsic value {s['iv']:.2f} by {s['iv_method']}: {s['iv_note']}." if ok(s.get("iv")) else "No reliable intrinsic value."))
    return dict(why=why, mis=mis, risk=risk, cat=cat, tech=tech, fund=fund)


# ---------------------------------------------------------------- backtest
def _stats(series: pd.Series, rf: float) -> dict:
    rets = series.pct_change().dropna()
    tot = series.iloc[-1] / series.iloc[0] - 1; yrs = len(rets) / 12
    cagr = (1 + tot) ** (1 / yrs) - 1 if yrs > 0 else None
    mdd = (series / series.cummax() - 1).min()
    sd = rets.std()
    sharpe = (rets.mean() - rf / 12) / sd * math.sqrt(12) if sd else None
    return dict(total=tot, cagr=cagr, mdd=mdd, sharpe=sharpe, series=series)


def backtest(monthly: pd.DataFrame, picks: list[str], years: int, rf: float = 0.023, trend10=False, mom12=False) -> dict | None:
    """monthly: month-end adjusted closes, columns = tickers. Equal-weight, monthly rebalanced."""
    m = monthly.iloc[-(years * 12 + 1):]
    picks = [p for p in picks if p in m.columns]
    if not picks: return None
    full = monthly[picks]
    vals = [1.0]
    for i in range(1, len(m)):
        gi = monthly.index.get_loc(m.index[i]); prev = full.iloc[gi - 1]; now = full.iloc[gi]
        elig = []
        for t in picks:
            if pd.isna(prev[t]) or pd.isna(now[t]): continue
            if trend10:
                w = full[t].iloc[max(0, gi - 10):gi].dropna()
                if len(w) < 10 or prev[t] < w.mean(): continue
            if mom12:
                if gi < 13 or pd.isna(full[t].iloc[gi - 13]) or full[t].iloc[gi - 2] / full[t].iloc[gi - 13] <= 1: continue
            elig.append(now[t] / prev[t] - 1)
        vals.append(vals[-1] * (1 + (sum(elig) / len(elig) if elig else 0)))
    return _stats(pd.Series(vals, index=m.index), rf)


def bench(monthly: pd.DataFrame, t: str, years: int, rf: float = 0.023) -> dict:
    s = monthly[t].iloc[-(years * 12 + 1):].dropna()
    return _stats(s / s.iloc[0], rf)
