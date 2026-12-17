"""Value + Momentum Ranker: live Streamlit app.

Layer 1 Discover: which stocks meet my criteria?   Layer 2 Analyze: why?   Layer 3 Act: entry, stop, risk/reward.
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from vmrank import data, engine, pipeline, rally
from vmrank.universe import BENCHMARKS, UNIVERSE

st.set_page_config(page_title="Value + Momentum Ranker", page_icon="📈", layout="wide")

VERM, INK, GREEN, RED, GREY = "#ff4a1c", "#111111", "#1c7c4a", "#b42318", "#8a817c"
st.markdown(f"""<style>
h1,h2,h3{{font-family:'Sofia Sans Condensed','Arial Narrow',sans-serif;font-weight:800;letter-spacing:-.01em}}
.tag{{display:inline-block;font-size:12px;font-weight:600;padding:1px 8px;border-radius:99px}}
.real{{background:#e3f2ea;color:{GREEN}}}.est{{background:#fff1d6;color:#8a5a00}}.sim{{background:{VERM};color:#fff}}
.sb{{color:{VERM};font-weight:700}}.b{{color:#c2340f;font-weight:600}}
div[data-testid="stMetricValue"]{{font-family:'Sofia Sans Condensed','Arial Narrow',sans-serif;font-weight:800}}
</style>
<link href="https://fonts.googleapis.com/css2?family=Sofia+Sans+Condensed:wght@800&display=swap" rel="stylesheet">""", unsafe_allow_html=True)

# ---------------------------------------------------------------- settings
def _secret(k, d):
    try:
        return float(st.secrets.get(k, d))
    except Exception:  # no secrets.toml
        return d


RF, ERP = _secret("RISK_FREE", 0.0496), _secret("ERP", 0.0462)
PRICE_TTL = 300


RESEARCH = ("NVDA", "AMD", "TSLA", "AMZN", "PLTR", "META", "GS", "C", "V", "BRK-B", "NKE", "AVGO", "XOM", "ASML", "GOOG", "MSFT")
SHORT = data.load_shortlist()
REF = data.load_market_ref()


@st.cache_data(ttl=PRICE_TTL, show_spinner="Pulling live prices…")
def get_daily(tickers: tuple):
    try:
        d = data.live_daily(list(tickers))
        if len(d) >= len(tickers) * 0.8:
            return d, "live", data.now_utc()
    except Exception as e:  # noqa: BLE001
        print("live prices failed:", e)
    return data.snapshot_daily(), "snapshot", "4 Dec 2026 close"


@st.cache_data(ttl=6 * 3600, show_spinner="Pulling fundamentals (first load takes about a minute)…")
def get_fund(tickers: tuple):
    stored = (SHORT or {}).get("fundamentals", {}) | {k: v for k, v in data.snapshot_fundamentals().items() if k not in (SHORT or {}).get("fundamentals", {})}
    try:
        f = data.live_fundamentals(list(tickers))
        if len(f) >= len(tickers) * 0.8:
            return f, "live"
        if f:  # partial (e.g. Yahoo rate limit): fill the gaps from the last scan / snapshot
            return {t: stored[t] for t in tickers if t in stored} | f, f"live for {len(f)} of {len(tickers)}, last scan for the rest"
    except Exception as e:  # noqa: BLE001
        print("live fundamentals failed:", e)
    return {t: stored[t] for t in tickers if t in stored}, "last scan / snapshot"


@st.cache_data(ttl=PRICE_TTL, show_spinner="Checking the market regime…")
def get_regime():
    try:
        d = data.live_daily(["SPY", "^VIX"], period="2y")
        r = rally.regime(d.get("SPY"), d.get("^VIX"))
        if r["label"] != "Unknown":
            return r, "live"
    except Exception as e:  # noqa: BLE001
        print("live regime failed:", e)
    return None, None


@st.cache_data(ttl=12 * 3600, show_spinner="Pulling monthly history…")
def get_monthly(tickers: tuple):
    try:
        m = data.live_monthly(tuple(tickers) + tuple(BENCHMARKS))
        if m.shape[1] >= len(tickers) * 0.8:
            return m, "live"
    except Exception as e:  # noqa: BLE001
        print("live monthly failed:", e)
    return data.snapshot_monthly(), "snapshot"


ss = st.session_state
ss.setdefault("cfg", engine.Config())
ss.setdefault("portfolio", {})
ss.setdefault("alerts", [])
ss.setdefault("ticker", "NVDA")
ss.setdefault("selected", [])

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("## Value + Momentum")
    layer = st.radio("Layer", ["1 · Discover", "2 · Analyze", "3 · Act"], label_visibility="collapsed")
    if SHORT:
        st.markdown(f"**Universe:** top {len(SHORT['tickers'])} of {SHORT['universe']['scored']:,} US stocks scanned")
        st.caption(f"Shortlist from the market scan of {SHORT['as_of']}. "
                   f"Scores are ranked against the whole scanned market.")
        add_research = st.toggle("Also show my research names", value=False, help=", ".join(RESEARCH))
    else:
        st.markdown(f"**Universe:** {len(UNIVERSE)} US large caps")
        st.caption("No market scan yet: run the 'Market scan' GitHub Action to build the top-60 shortlist.")
        add_research = False
    auto = st.toggle("Auto-refresh every 5 min", value=False, help="Re-pulls prices and recomputes everything.")
    if st.button("Refresh prices now", width="stretch"):
        get_daily.clear(); st.rerun()
    st.caption("Prices refresh at most every 5 minutes, fundamentals every 6 hours.")
if auto:
    try:
        from streamlit_autorefresh import st_autorefresh
        st_autorefresh(interval=PRICE_TTL * 1000, key="auto")
    except ImportError:
        st.sidebar.warning("streamlit-autorefresh not installed")

TICKERS = tuple(dict.fromkeys((SHORT["tickers"] if SHORT else list(UNIVERSE)) + (list(RESEARCH) if add_research else [])))
daily, px_mode, px_time = get_daily(TICKERS)
fund, f_mode = get_fund(TICKERS)
cfg: engine.Config = ss.cfg
U = pipeline.build(daily, fund, RF, ERP, cfg, ref=REF if SHORT else None)
for s_ in U:
    s_["in_shortlist"] = bool(SHORT and s_["t"] in SHORT["tickers"])
BY = {s["t"]: s for s in U}
if ss.ticker not in BY: ss.ticker = U[0]["t"]

et = datetime.now(ZoneInfo("America/New_York"))
open_now = et.weekday() < 5 and (et.hour, et.minute) >= (9, 30) and et.hour < 16
st.title("Value + Momentum ranking")
if px_mode == "live":
    st.caption(f"Live Yahoo Finance prices as of {px_time} (market {'open' if open_now else 'closed'}; Yahoo quotes can lag by a few minutes) · "
               f"fundamentals: {f_mode} · {len(U)} stocks · rf {RF:.2%}, ERP {ERP:.2%} (Damodaran)")
elif SHORT:
    st.warning("Live data is unavailable from this server, so prices are from the bundled snapshot and only cover the original 67 names.")
else:
    st.warning("Live data is unavailable from this server, so the app is showing the bundled snapshot from the 4 Dec 2026 close. "
               "On Streamlit Community Cloud yfinance normally reaches Yahoo and this banner disappears.")

RATING_ORDER = engine.RATINGS


def fmt_pct(x, d=1): return "–" if not engine.ok(x) else f"{x*100:.{d}f}%"
def fmt_n(x, d=2): return "–" if not engine.ok(x) else f"{x:,.{d}f}"


def table(rows):
    return pd.DataFrame([{
        "Rank": s["rank"], "Ticker": s["t"], "Company": s["name"], "Sector": s["sector"], "Price": s["price"], "Score": s["score"],
        "Rating": s["rating"], "Value": s["value"], "Quality": s["quality"], "Momentum": s["momentum"], "Health": s["health"], "Technical": s["technical"],
        "Risk (100=safest)": s["risk"], "Accum.": s["accum"], "Altman Z": s.get("altman"), "Piotroski": s.get("piotroski"),
        "RS": s["rs"], "Fwd P/E": s.get("fpe"), "ROIC %": (s["roic"] * 100 if engine.ok(s.get("roic")) else None),
        "Intrinsic value": s.get("iv"), "Discount %": (s["mos"] * 100 if engine.ok(s.get("mos")) else None),
        "Entry zone": f"{s['entries']['Balanced']['lo']:.2f}–{s['entries']['Balanced']['hi']:.2f}",
        "Stop": s["stops"]["Normal"]["v"], "R/R": s["rr"], "In buy zone": s["in_buy_zone"], "6-mo %": s["r6m"] * 100} for s in rows])


PILLARS = ["Score", "Value", "Quality", "Momentum", "Health", "Technical", "Risk (100=safest)"]
NUMCFG = {c: st.column_config.NumberColumn(format="%.0f") for c in PILLARS + ["Accum."]} | {
    "Altman Z": st.column_config.NumberColumn(format="%.1f"), "Piotroski": st.column_config.NumberColumn(format="%.0f"),
    "Price": st.column_config.NumberColumn(format="%.2f"), "Intrinsic value": st.column_config.NumberColumn(format="%.2f"),
    "Stop": st.column_config.NumberColumn(format="%.2f"), "R/R": st.column_config.NumberColumn(format="%.1f"),
    "Discount %": st.column_config.NumberColumn(format="%.0f%%"), "ROIC %": st.column_config.NumberColumn(format="%.1f"),
    "Fwd P/E": st.column_config.NumberColumn(format="%.1f"), "6-mo %": st.column_config.NumberColumn(format="%.1f")}


def pick_ticker(key):
    opts = sorted(BY)
    t = st.selectbox("Stock", opts, index=opts.index(ss.ticker), key=key, format_func=lambda t: f"{t} · {BY[t]['name']}")
    ss.ticker = t
    return BY[t]


def price_chart(s, mode):
    w = s["weekly"]
    fig = go.Figure(go.Scatter(x=w.index, y=w.values, mode="lines", line=dict(color=INK, width=2), name="Weekly close"))
    def hl(y, txt, col, dash=None):
        fig.add_hline(y=y, line=dict(color=col, dash=dash or "solid", width=1.5), annotation_text=f"{txt} {y:.2f}", annotation_position="right")
    if mode == "act":
        for (k, z), op in zip(s["entries"].items(), (.12, .22, .32)):
            fig.add_hrect(y0=z["lo"], y1=z["hi"], fillcolor=VERM, opacity=op, line_width=0, annotation_text=k, annotation_position="left")
        for k, st_ in s["stops"].items(): hl(st_["v"], f"{k} stop", RED, None if k == "Normal" else "dot")
        hl(s["tp"], "Target", GREEN)
    else:
        hl(s["ma50"], "50d", INK, "dot"); hl(s["ma200"], "200d", GREY, "dot")
        if engine.ok(s.get("iv")) and s["iv"] < w.max() * 1.6: hl(s["iv"], "Value", GREEN)
    fig.add_scatter(x=[w.index[-1]], y=[s["price"]], mode="markers", marker=dict(color=VERM, size=10), name="Last")
    fig.update_layout(height=380, margin=dict(l=10, r=110, t=10, b=10), showlegend=False, plot_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, width="stretch")


def breakdown(title, sc, rows):
    st.markdown(f"#### {title} · {sc:.0f}")
    df = pd.DataFrame(rows, columns=["Metric", "Value", "Percentile"])
    st.dataframe(df, hide_index=True, width="stretch",
                 column_config={"Percentile": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f")})


def fv(k, v):
    if v is None: return "–"
    if isinstance(v, str): return v
    if k in engine.PCT_KEYS or any(w in str(k).lower() for w in ("change", "surprise", "revision", "vs 50", "vs 200", "return")): return fmt_pct(v)
    return fmt_n(v, 0 if abs(v) >= 100 else 2)



RR_SORT = {"pullback": ("z20", 1), "deep_value": ("value", -1), "leader": ("mom_adj", -1), "vol_shock": ("atr_ratio", -1)}
RR_COLS = {"Price": "%.2f", "RSI(2)": "%.0f", "20d z": "%.1f", "RSI(14)": "%.0f", "vs 200d %": "%.1f", "From 52w high %": "%.1f", "12-1 mo %": "%.1f",
           "Mom ÷ vol": "%.2f", "ATR 14/100": "%.2f", "Vol 20d/1y": "%.2f", "Value": "%.0f", "Quality": "%.0f", "Health": "%.0f", "Score": "%.0f",
           "Piotroski": "%.0f", "Altman Z": "%.1f", "FCF yield %": "%.1f"}


def rr_table(rows, key=None):
    if key:
        f, d = RR_SORT[key]
        rows = sorted(rows, key=lambda r: d * r[f] if engine.ok(r.get(f)) else 1e9)
    p = lambda v: v * 100 if engine.ok(v) else None
    df = pd.DataFrame([{
        "Ticker": r["t"], "Company": r.get("name"), "Sector": r.get("sector"),
        "New today": "NEW" if r.get("new") else "", "Lists": ", ".join(rally.LISTS[k] for k in r["lists"]), "Flags": ", ".join(r["flags"]),
        "Price": r["price"], "RSI(2)": r["rsi2"], "20d z": r["z20"], "RSI(14)": r["rsi14"], "vs 200d %": p(r["price"] / r["ma200"] - 1),
        "From 52w high %": p(r["dd52"]), "12-1 mo %": p(r["mom12_1"]), "Mom ÷ vol": r.get("mom_adj"), "ATR 14/100": r["atr_ratio"], "Vol 20d/1y": r["vol_ratio"],
        "Value": r.get("value"), "Quality": r.get("quality"), "Health": r.get("health"), "Score": r.get("score"),
        "Piotroski": r.get("piotroski"), "Altman Z": r.get("altman"), "FCF yield %": p(r.get("fcfy"))} for r in rows])
    if not len(df):
        st.info("No stocks pass these rules today."); return
    st.dataframe(df, hide_index=True, width="stretch", height=min(560, 38 + 35 * len(df)),
                 column_config={c: st.column_config.NumberColumn(format=f) for c, f in RR_COLS.items()})


def rally_tab():
    st.subheader("Rally & Rebound")
    RR = data.load_rally()
    reg, reg_mode = get_regime()
    if not reg and RR: reg, reg_mode = RR["regime"], f"last scan ({RR['as_of']})"
    if reg and reg.get("label") != "Unknown":
        box = {"Rally": st.success, "Caution": st.warning, "Panic / rebound": st.error}[reg["label"]]
        bits = []
        if engine.ok(reg.get("vix")): bits.append(f"VIX {reg['vix']:.1f}")
        if engine.ok(reg.get("spy")): bits.append(f"S&P 500 (SPY) {'above' if reg['spy'] > reg['spy_ma200'] else 'below'} its 200-day average, {reg['spy_dd']*100:.1f}% from its 52-week high")
        box(f"**Market regime: {reg['label']}** · {' · '.join(bits)}  \n{reg['advice']}")
        st.caption(f"Regime data: {reg_mode}. Rally = SPY above its 200-day and VIX under 20 · Caution = SPY below its 200-day or VIX 20–30 · "
                   "Panic / rebound = VIX above 30 or SPY 15% or more below its 52-week high.")
    else:
        st.caption("Market regime unavailable (SPY/VIX could not be fetched).")

    scopes = (["Whole market (last scan)"] if RR else []) + ["My shortlist (live prices)"]
    scope = st.radio("Scan", scopes, horizontal=True, key="rr_scope",
                     help="Whole market = every stock the daily scan scored, as of its last run. Shortlist = the names in this app, on live prices.")
    if scope.startswith("Whole"):
        rows, new_ok = RR["rows"], len(RR.get("history", [])) > 1
        st.caption(f"{RR['scored']:,} stocks scored in the scan of {RR['as_of']} (prices to {RR['date']}). "
                   "**New today** = on a list now but not in the previous scan.")
    else:
        rows, new_ok = rally.classify(U, daily), False
        st.caption(f"{len(U)} shortlist names on {px_mode} prices. The 12-1 momentum cut-off and Value floor are taken within the shortlist here.")
    if not RR:
        st.info("The whole-market lists appear after the next 'Market scan' run.")

    counts = {k: sum(k in r["lists"] for r in rows) for k in rally.LISTS}
    n_new = sum(bool(r.get("new")) for r in rows)
    tabs = st.tabs([f"New today ({n_new})"] + [f"{v} ({counts[k]})" for k, v in rally.LISTS.items()])
    with tabs[0]:
        if not new_ok:
            st.info("New today needs two scans to compare, so it starts after the next whole-market scan." if scope.startswith("Whole")
                    else "New today is tracked for the whole-market scan; switch the scan above.")
        else:
            for k, v in rally.LISTS.items():
                nr = [r for r in rows if k in r.get("new", [])]
                if nr:
                    st.markdown(f"**{v}** · {len(nr)} new")
                    rr_table(nr, k)
            if not n_new: st.info("Nothing new on any list since the previous scan.")
    desc = {
        "pullback": "A short-term dip inside a long-term uptrend, in a company with a sound balance sheet. Sorted by how stretched below its 20-day average it is.",
        "deep_value": "Higher risk: far below its high and its 200-day average, but cheap, financially healthy, and already bouncing. Sorted by Value score.",
        "leader": "Sustained rally: strong 12-1 month momentum near the 52-week high with a rising trend. Value is a guardrail, not the driver. Sorted by momentum per unit of volatility.",
        "vol_shock": "Daily range or volatility is at least 1.5× its normal level. Expect big moves either way; size down. Sorted by ATR 14/100.",
    }
    for tab, k in zip(tabs[1:], rally.LISTS):
        with tab:
            st.caption(desc[k])
            rr_table([r for r in rows if k in r["lists"]], k)

    with st.expander("Rules and research behind these lists"):
        st.markdown(f"""
**Pullback in an uptrend**: close above the 200-day MA · RSI(2) ≤ {rally.RSI2_MAX} or 20-day z-score ≤ {rally.Z_MAX:g} ·
Piotroski ≥ {rally.PIOTROSKI_MIN}, Altman Z ≥ {rally.ALTMAN_MIN} (not applied to financials), positive free cash flow.

**Deep-value rebound**: ≥ {abs(rally.DEEP_DD)*100:.0f}% below the 52-week high and below the 200-day MA · RSI(14) under {rally.RSI14_LOW} in the last 10 days
and the close back above the 10-day MA · Value ≥ {rally.DEEP_VALUE_MIN} and Financial health ≥ {rally.DEEP_HEALTH_MIN}.

**Momentum leader**: close > 50-day MA > 200-day MA, 200-day rising over 20 days · 12-1 month return in the top {(1-rally.MOM_TOP)*100:.0f}% of the scan ·
within {abs(rally.NEAR_HIGH)*100:.0f}% of the 52-week high · positive free cash flow and Value not in the bottom {rally.VALUE_FLOOR_PCT*100:.0f}%.

**Volatility shock**: ATR(14) ÷ ATR(100) ≥ {rally.SHOCK} or 20-day vol ÷ 1-year vol ≥ {rally.SHOCK}.

**Flags**: *capitulation volume* = a down day on ≥ {rally.CAPITULATION_VOL:g}× the 20-day average volume in the last 3 sessions · *turning up* = close above the prior day's high ·
*squeeze* = Bollinger bandwidth at its 6-month low · *extended* = ≥ {rally.EXT_MA50*100:.0f}% above the 50-day MA or RSI(14) above {rally.EXT_RSI}.

Research: Asness, Moskowitz & Pedersen, *Value and Momentum Everywhere* (2013) · Daniel & Moskowitz, *Momentum Crashes* (2016) ·
Barroso & Santa-Clara, *Momentum Has Its Moments* (2015) · George & Hwang, *The 52-Week High and Momentum Investing* (2004) ·
Jegadeesh (1990) and Lehmann (1990) on short-term reversal · Connors' RSI(2) · Faber's 10-month trend filter. These are screens, not advice.
""")


# ================================================================ LAYER 1: DISCOVER
if layer.startswith("1"):
    t1, t2, t3, t4 = st.tabs(["Screener", "Best opportunities", "Backtest", "Rally & Rebound"])
    with t1:
        c1, c2 = st.columns([3, 2])
        with c1:
            st.subheader("Which stocks are cheap and starting to rise?")
            col = {"Exceptional": "#b81d00", "Strong Buy": VERM, "Buy": "#ff9a7c", "Watchlist": "#b9b1ad", "Avoid": "#dcd6d3"}
            fig = go.Figure()
            for r in RATING_ORDER[::-1]:
                g = [s for s in U if s["rating"] == r]
                fig.add_scatter(x=[s["value"] for s in g], y=[s["momentum"] for s in g], mode="markers+text" if r in ("Exceptional", "Strong Buy", "Buy") else "markers",
                                text=[s["t"] for s in g], textposition="middle right", name=r,
                                marker=dict(size=[6 + s["quality"] / 8 for s in g], color=col[r], line=dict(width=0)),
                                hovertemplate="%{customdata}<extra></extra>",
                                customdata=[f"{s['t']} · score {s['score']:.0f} · V {s['value']:.0f} Q {s['quality']:.0f} M {s['momentum']:.0f}" for s in g])
            fig.add_shape(type="rect", x0=50, x1=100, y0=50, y1=100, fillcolor=VERM, opacity=.08, line_width=0)
            fig.add_annotation(x=98, y=97, text="Cheap & rising", showarrow=False, font=dict(color=VERM), xanchor="right")
            fig.update_layout(height=460, xaxis=dict(title="Value score →", range=[0, 100]), yaxis=dict(title="Momentum score →", range=[0, 100]),
                              margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=-0.15), plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(fig, width="stretch")
            st.caption("Right = cheaper, up = stronger momentum, bigger = higher quality.")
        with c2:
            st.subheader("Top 10")
            for s in U[:10]:
                cls = "sb" if s["rating"] in ("Exceptional", "Strong Buy") else "b" if s["rating"] == "Buy" else ""
                st.markdown(f"**{s['rank']}. {s['t']}** {s['name']} — **{s['score']:.0f}** <span class='{cls}'>{s['rating']}</span>", unsafe_allow_html=True)
            cnt = pd.Series([s["rating"] for s in U]).value_counts()
            st.caption(" · ".join(f"{cnt.get(r, 0)} {r}" for r in RATING_ORDER))
        st.subheader("Screen the universe")
        f1, f2, f3, f4, f5, f6 = st.columns(6)
        sec = f1.multiselect("Sector", sorted({s["sector"] for s in U}))
        rt = f2.multiselect("Rating", RATING_ORDER)
        mn = f3.slider("Min score", 0, 100, 0)
        mpe = f4.number_input("Max fwd P/E", 0.0, 500.0, 0.0, help="0 = any")
        mroic = f5.number_input("Min ROIC %", -50.0, 200.0, -50.0)
        a200 = f6.checkbox("Above 200-day")
        rows = [s for s in U if (not sec or s["sector"] in sec) and (not rt or s["rating"] in rt) and s["score"] >= mn
                and (not mpe or (engine.ok(s.get("fpe")) and 0 < s["fpe"] <= mpe)) and (mroic <= -50 or (engine.ok(s.get("roic")) and s["roic"] * 100 >= mroic))
                and (not a200 or s["price"] > s["ma200"])]
        df = table(rows)[["Rank", "Ticker", "Company", "Sector", "Price", "Score", "Rating", "Value", "Quality", "Momentum", "Health", "Technical", "Risk (100=safest)", "RS", "Fwd P/E", "ROIC %", "6-mo %"]]
        st.caption("Tick rows to select stocks, then open **2 · Analyze** in the sidebar to compare them and see each one in detail.")
        ev = st.dataframe(df, hide_index=True, width="stretch", column_config=NUMCFG, on_select="rerun", selection_mode="multi-row", height=520, key="scr_table")
        if ev.selection.rows:
            ss.selected = df.iloc[ev.selection.rows]["Ticker"].tolist()
            ss.ticker = ss.selected[0]
        if ss.get("selected"):
            c1, c2 = st.columns([5, 1])
            c1.info(f"Selected for Analyze: {', '.join(ss.selected)}")
            if c2.button("Clear selection"):
                ss.selected = []; st.rerun()

    with t2:
        st.subheader("Best opportunities")
        st.markdown("Intrinsic values, entries, stops and risk/reward are model estimates <span class='tag est'>estimated</span> on live prices and fundamentals <span class='tag real'>real</span>.", unsafe_allow_html=True)
        k = st.radio("Rank by", ["1 · Overall score", "2 · Margin of safety", "3 · Risk/reward"], horizontal=True)
        key = {"1": "score", "2": "mos", "3": "rr"}[k[0]]
        hide = st.checkbox("Hide Avoid", key="hideav")
        rows = sorted([s for s in U if not hide or s["rating"] != "Avoid"],
                      key=lambda s: -(s.get(key) if engine.ok(s.get(key)) else -1e9))
        df = table(rows)
        df.insert(0, "#", range(1, len(df) + 1))
        st.dataframe(df[["#", "Ticker", "Company", "Sector", "Price", "Score", "Rating", "Value", "Quality", "Momentum", "Health", "Technical", "Risk (100=safest)", "Intrinsic value",
                         "Discount %", "Entry zone", "Stop", "R/R", "In buy zone"]], hide_index=True, width="stretch", column_config=NUMCFG, height=640)
        st.caption("Entry = balanced entry zone; Stop = normal stop; R/R = (target − entry) ÷ (entry − stop). Target = intrinsic value capped at the higher of the "
                   "52-week high and analyst target, or next resistance when price is above value. Risk score: 100 = safest.")

    with t3:
        st.subheader("Backtest a screen")
        st.markdown("<span class='tag sim'>Simulated selection</span> Prices are real monthly data (dividends reinvested for stocks, SPY, QQQ). "
                    "Fundamental filters use **today's** numbers on **today's** large caps, so results carry look-ahead and survivorship bias. "
                    "Only the trend rules are applied point-in-time.", unsafe_allow_html=True)
        METRICS = {"ROIC %": ("roic", 100), "ROE %": ("roe", 100), "PEG": ("peg", 1), "P/E": ("pe", 1), "Forward P/E": ("fpe", 1), "Debt/Equity": ("de", 1),
                   "Gross margin %": ("gm", 100), "Operating margin %": ("om", 100), "FCF yield %": ("fcfy", 100), "EV/EBITDA": ("evebitda", 1),
                   "EPS growth est. %": ("g5", 100), "Value score": ("value", 1), "Quality score": ("quality", 1), "Momentum score": ("momentum", 1),
                   "Financial health score": ("health", 1), "Technical score": ("technical", 1), "Risk score (100=safest)": ("risk", 1),
                   "Altman Z": ("altman", 1), "Piotroski F": ("piotroski", 1), "Interest coverage": ("int_cov", 1), "Overall score": ("score", 1)}
        default = pd.DataFrame([["ROIC %", ">", 15.0], ["PEG", "<", 1.5], ["Debt/Equity", "<", 0.5]], columns=["Metric", "Op", "Value"])
        crit = st.data_editor(ss.get("crit", default), num_rows="dynamic", width="stretch", key="crit_ed",
                              column_config={"Metric": st.column_config.SelectboxColumn(options=list(METRICS)), "Op": st.column_config.SelectboxColumn(options=[">", "<"])})
        c1, c2 = st.columns(2)
        tr10 = c1.checkbox("Hold only when price > 10-month average (point-in-time)")
        m12 = c2.checkbox("Hold only when 12-1 month return > 0 (point-in-time)")

        def passes(s):
            for _, r in crit.dropna().iterrows():
                k_, mult = METRICS[r["Metric"]]; v = s.get(k_)
                if not engine.ok(v) or (k_ in ("peg", "pe", "fpe", "evebitda") and v <= 0): return False
                v *= mult
                if not (v > r["Value"] if r["Op"] == ">" else v < r["Value"]): return False
            return True
        picks = [s["t"] for s in U if passes(s)]
        st.write(f"**{len(picks)} stocks pass today:** {', '.join(picks) or 'none'}")
        monthly, m_mode = get_monthly(TICKERS)
        if picks:
            res = []
            for y in (1, 3, 5, 10):
                for name, r in [("Screen (simulated)", engine.backtest(monthly, picks, y, trend10=tr10, mom12=m12))] + [(lab, engine.bench(monthly, b, y)) for b, lab in BENCHMARKS.items()]:
                    if r: res.append({"Period": f"{y}y", "Series": name, "Total return": r["total"] * 100, "Annualized": r["cagr"] * 100, "Max drawdown": r["mdd"] * 100, "Sharpe": r["sharpe"], "_s": r["series"]})
            per = st.radio("Chart period", ["1y", "3y", "5y", "10y"], index=2, horizontal=True)
            fig = go.Figure()
            for r, c in zip([x for x in res if x["Period"] == per], [VERM, INK, GREY, GREEN]):
                s_ = r["_s"]; fig.add_scatter(x=s_.index.to_timestamp(), y=(s_ - 1) * 100, name=r["Series"], line=dict(color=c, width=3 if c == VERM else 2))
            fig.update_layout(height=360, yaxis_title="Cumulative return %", margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="rgba(0,0,0,0)", legend=dict(orientation="h", y=-0.2))
            st.plotly_chart(fig, width="stretch")
            st.dataframe(pd.DataFrame(res).drop(columns="_s"), hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="%.1f%%") for c in ["Total return", "Annualized", "Max drawdown"]} | {"Sharpe": st.column_config.NumberColumn(format="%.2f")})
            st.caption(f"Monthly data: {m_mode}. Equal weight, monthly rebalance, no costs. Sharpe uses 2.3%/yr (average 3-month T-bill 2016–2026). "
                       "FTSE 100 is the price index in GBP (no dividends), so it understates UK returns by about 3–4%/yr.")

    with t4:
        rally_tab()

# ================================================================ LAYER 2: ANALYZE
elif layer.startswith("2"):
    t1, t2 = st.tabs(["Stock tear sheet", "Method & weights"])
    with t1:
        sel = [t for t in ss.get("selected", []) if t in BY]
        scope = st.radio("Show", ["Stocks I selected in Discover", "Whole shortlist"] if sel else ["Whole shortlist"], horizontal=True,
                         help="Tick rows in the Discover screener to build your selection.")
        rows = [BY[t] for t in sel] if scope.startswith("Stocks I") else U
        rows = sorted(rows, key=lambda x: -x["score"])
        st.subheader(f"{len(rows)} stocks · click a row for the full breakdown")
        adf = pd.DataFrame([{
            "Rank": s["rank"], "Ticker": s["t"], "Company": s["name"], "Sector": s["sector"], "Price": s["price"], "Score": s["score"],
            "Rating": s["rating"], "Value": s["value"], "Quality": s["quality"], "Momentum": s["momentum"], "Health": s["health"],
            "Technical": s["technical"], "Risk (100=safest)": s["risk"], "Accum.": s["accum"],
            "Intrinsic value": s.get("iv"), "Discount %": (s["mos"] * 100 if engine.ok(s.get("mos")) else None),
            "In buy zone": s["in_buy_zone"]} for s in rows])
        acfg = NUMCFG | {c: st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f") for c in PILLARS + ["Accum."]}
        aev = st.dataframe(adf, hide_index=True, width="stretch", column_config=acfg, on_select="rerun", selection_mode="single-row",
                           height=min(640, 38 + 35 * len(adf)), key="an_table")
        if aev.selection.rows:
            ss.ticker = adf.iloc[aev.selection.rows[0]]["Ticker"]
        elif ss.ticker not in {x["t"] for x in rows}:
            ss.ticker = rows[0]["t"]
        s = BY[ss.ticker]
        st.markdown(f"### {s['t']} · {s['name']}")
        st.caption(f"{s['sector']} · rank {s['rank']} of {len(U)} · {s['rating']} · price {fmt_n(s['price'])} · score {s['score']:.0f} · "
                   f"intrinsic value {fmt_n(s.get('iv'))} ({s['iv_method']})")
        th = engine.thesis(s, U)
        with st.expander("Price chart", expanded=True):
            price_chart(s, "an")
        f0 = lambda x: "–" if not engine.ok(x) else f"{x:.0f}"
        det = lambda D: [(d["label"] + (f" ({d['note']})" if d.get("note") else ""), fv(d["k"], d["v"]), d["p"]) for d in D]
        with st.expander(f"Value {f0(s['value'])} ({cfg.wV:.0f}%): metric by metric"):
            breakdown("Value", s["value"] or 0, det(s["v_detail"]))
        with st.expander(f"Quality {f0(s['quality'])} ({cfg.wQ:.0f}%): metric by metric"):
            breakdown("Quality", s["quality"] or 0, det(s["q_detail"]))
        with st.expander(f"Momentum {f0(s['momentum'])} ({cfg.wM:.0f}%): metric by metric"):
            breakdown("Momentum", s["momentum"] or 0, [(l, str(v) if k == "rs" else fv(l, v), p) for k, (l, v, p) in s["m_detail"].items()])
        with st.expander(f"Financial health {f0(s['health'])} ({cfg.wH:.0f}%): Altman Z, Piotroski F, leverage, coverage"):
            breakdown("Financial health", s["health"] or 0, det(s["h_detail"]))
            if s.get("piotroski_tests"):
                st.markdown("**Piotroski tests:** " + " · ".join(("✅ " if v else "❌ ") + k for k, v in s["piotroski_tests"].items()))
            if engine.ok(s.get("altman")) and not engine.is_fin(s):
                z = s["altman"]; st.caption(f"Altman Z {z:.2f}: " + ("safe zone (> 3)" if z > 3 else "grey zone (1.8–3)" if z >= 1.8 else "distress zone (< 1.8)"))
            elif engine.is_fin(s):
                st.caption("Altman Z, debt/equity and interest coverage are not meaningful for banks and insurers, so health uses the Piotroski score only.")
        with st.expander(f"Technical setup {f0(s['technical'])} ({cfg.wT:.0f}%): RSI, 50/200-day, cross, support/resistance"):
            breakdown("Technical setup", s["technical"] or 0, [(l, fv(l, v), p) for k, (l, v, p) in s["t_detail"].items()])
        with st.expander(f"Risk score {f0(s['risk'])} / 100 (100 = safest; not in the rank, used for sizing)"):
            for name, (rows_, sc, w) in s["r_detail"].items():
                breakdown(f"{name}", sc or 0, [(l, fv(l, v), p) for l, v, p in rows_])
        with st.expander(f"Institutional accumulation {s['accum']:.0f}"):
            breakdown("Institutional accumulation", s["accum"], [(l, fv(l, v), p) for l, v, p, _ in s["a_detail"]])
        with st.expander("Intrinsic value and discount to fair value"):
            st.markdown(f"**{fmt_n(s.get('iv'))}** by {s['iv_method']} · discount to fair value "
                        f"**{'< −200%' if engine.ok(s.get('mos')) and s['mos'] < -2 else fmt_pct(s.get('mos'), 0)}** · risk score {f0(s['risk'])} (100 = safest)")
            st.write(s["iv_note"])
        for title, k_ in [("Why it is attractive", "why"), ("Why it may be mispriced", "mis"), ("Key risks", "risk"),
                          ("Potential catalysts", "cat"), ("Technical outlook", "tech"), ("Fundamental outlook", "fund")]:
            with st.expander(title):
                st.markdown("\n".join(f"- {x}" for x in th[k_]) if isinstance(th[k_], list) else th[k_])
        with st.expander("Trade plan summary (full plan in 3 · Act)"):
            z = s["entries"]["Balanced"]
            st.markdown(f"Balanced entry **{z['lo']:.2f}–{z['hi']:.2f}** · normal stop **{s['stops']['Normal']['v']:.2f}** · "
                        f"target **{s['tp']:.2f}** ({s['tp_basis']}) · risk/reward **{s['rr']:.1f}** · "
                        + ("in the buy zone now" if s["in_buy_zone"] else "not in the buy zone"))
        st.caption("Thesis text is generated from the numbers, not from news.")
    with t2:
        st.subheader("Method & weights")
        st.write(("Every metric is a percentile rank against the whole scanned market" if SHORT else "Every metric is a percentile rank within the universe") + " (0 = worst, 100 = best), then averaged. Change weights and every page re-ranks.")
        c = st.columns(5)
        w = dict(wV=c[0].number_input("Value %", 0, 100, int(cfg.wV)), wQ=c[1].number_input("Quality %", 0, 100, int(cfg.wQ)),
                 wM=c[2].number_input("Momentum %", 0, 100, int(cfg.wM)), wH=c[3].number_input("Financial health %", 0, 100, int(cfg.wH)),
                 wT=c[4].number_input("Technicals %", 0, 100, int(cfg.wT)))
        c = st.columns(5)
        new = engine.Config(**w, exceptional=c[0].number_input("Exceptional ≥", 0, 100, int(cfg.exceptional)),
                            strong=c[1].number_input("Strong Buy ≥", 0, 100, int(cfg.strong)), buy=c[2].number_input("Buy ≥", 0, 100, int(cfg.buy)),
                            watch=c[3].number_input("Watchlist ≥", 0, 100, int(cfg.watch)), sector_neutral=c[4].checkbox("Sector-neutral", cfg.sector_neutral))
        if new != cfg: ss.cfg = new; st.rerun()
        st.markdown("""
**Overall score** = 35% Value + 25% Quality + 20% Momentum + 10% Financial health + 10% Technical setup. If a pillar has no data, it drops out and the others are re-weighted. Ratings: 90+ Exceptional, 80–89 Strong Buy, 70–79 Buy, 60–69 Watchlist, under 60 Avoid. Because every metric is a percentile, an average stock scores about 50, so most of the market lands in Avoid by design.

**Value (35%)**: P/E, PEG, P/B, EV/EBITDA (lower is better), FCF yield (higher is better). A loss-maker scores 0 on that multiple. EV/EBITDA is skipped for financials.

**Quality (25%)**: ROE, ROIC, ROA (higher is better), operating-margin stability (standard deviation of yearly operating margin over 4 years; lower is better). ROA is skipped for financials. ROIC = operating income × (1 − 21%) ÷ (debt + equity − cash).

**Momentum (20%)**: 6-month return, 12-month return and RS rating (0.4 × 3-month + 0.2 × 6/9/12-month return, ranked 1–99), equally weighted.

**Financial health (10%)**: Altman Z-Score (1.2 WC/TA + 1.4 RE/TA + 3.3 EBIT/TA + 0.6 MVE/TL + 1.0 Sales/TA), Piotroski F-Score (nine tests on the last two fiscal years), debt/equity, interest coverage (EBIT ÷ interest). For banks and insurers only Piotroski is used.

**Technical setup (10%)**: RSI(14) (best at 50–70, plus its 20-day direction), price above the 50-day and 200-day averages, golden/death cross, support/resistance (a breakout scores 100; otherwise more room between price and resistance relative to the support–resistance range scores higher).

**Risk score (0–100, 100 = safest; not in the rank)**: Financial risk 40% (debt/equity, interest coverage, current ratio), Business quality 30% (ROIC, ROA, margin stability), Price risk 15% (beta, 1-year volatility, 1-year max drawdown), Earnings quality 15% (FCF ÷ net income, operating cash-flow growth). Position sizes in 3 · Act scale the risk budget by 0.5× (riskiest) to 1.5× (safest).

**Accumulation score (shown, not ranked)**: change in top institutional holders' positions from the latest 13F (35%), up/down volume and 20- vs 100-day volume (25%), breaking resistance (20%), earnings revisions (20%, *proxy*: last EPS surprise and forward vs trailing EPS).

**Intrinsic value** *(estimated)*: cost of equity = risk-free + β (capped 0.8–1.8) × ERP. Two-stage FCF DCF by default; Excess Returns for banks, brokers, AXP and Berkshire; EBITDA × 6.5 less net debt for energy (EV/DACF proxy); pharma (rNPV) and conglomerates (SOTP) use the DCF and are labelled proxies; captive-finance, utility and negative-FCF cases use an equity DCF on forward EPS.

**Live re-pricing**: fundamentals are cached for 6 hours, but every multiple (P/E, EV/EBITDA, FCF yield…) is rescaled to the live price on each refresh, so value scores move intraday.
""")
        st.dataframe(pd.DataFrame([
            ["Prices, volumes, moving averages, RSI, ATR, support/resistance", "Yahoo Finance via yfinance", "Real (near real-time)"],
            ["Multiples, margins, returns, growth, analyst targets", "Yahoo Finance via yfinance", "Real"],
            ["Institutional ownership change", "Yahoo top institutional holders (13F, lags up to a quarter)", "Real"],
            ["Risk-free rate, equity risk premium", "Damodaran, 1 Dec 2026 (override in Streamlit secrets)", "Real"],
            ["Earnings revisions", "EPS surprise + forward vs trailing EPS", "Estimated (proxy)"],
            ["Intrinsic value, entries, stops, targets, R/R, expected return, thesis", "Models in this app", "Estimated"],
            ["Backtest selection", "Today's fundamentals on past prices", "Simulated"]], columns=["Data", "Source", "Status"]), hide_index=True, width="stretch")

# ================================================================ LAYER 3: ACT
else:
    t1, t2, t3 = st.tabs(["Trade plan", "Portfolio", "Alerts"])
    with t1:
        c = st.columns([2, 1, 1])
        with c[0]: s = pick_ticker("act_t")
        acct = c[1].number_input("Account size $", 0, 100_000_000, 100_000, step=5000)
        rp0 = c[2].number_input("Base risk per trade %", 0.0, 10.0, 1.0, step=0.25) / 100
        mult = 0.5 + (s["risk"] if engine.ok(s.get("risk")) else 50) / 100
        rp = rp0 * mult
        st.subheader(f"Trade plan: {s['t']}")
        st.caption(f"Risk score {s['risk']:.0f}/100 (100 = safest) → risk budget {rp0:.2%} × {mult:.2f} = **{rp:.2%}** of the account on this trade."
                   if engine.ok(s.get("risk")) else "No risk score, so the base risk budget is used.")
        st.caption(f"Last {s['price']:.2f} · ATR(14) {s['atr']:.2f} ({s['atr']/s['price']:.1%}) · " + ("**In the buy zone now**" if s["in_buy_zone"] else "Not in the buy zone") +
                   f" · target {s['tp']:.2f} ({s['tp_basis']})")
        price_chart(s, "act")
        a, b, d = st.columns(3)
        with a:
            st.markdown("**Where should I enter?**")
            for k, z in s["entries"].items():
                mid = (z["lo"] + z["hi"]) / 2; sp = engine.stop_for(s, mid); per = mid - sp
                sh = int(acct * rp / per) if per > 0 else 0
                st.markdown(f"**{k}** {z['lo']:.2f}–{z['hi']:.2f}  \n<small>{z['basis']} · stop {sp:.2f} · R/R {max(0, (s['tp'] - mid) / per):.1f} · {sh:,} sh</small>", unsafe_allow_html=True)
        with b:
            st.markdown("**What's my stop loss?**")
            for k, z in s["stops"].items():
                st.markdown(f"**{k}** {z['v']:.2f}  \n<small>{z['basis']} · {z['v']/s['entry']-1:.1%} from entry</small>", unsafe_allow_html=True)
        with d:
            st.markdown("**What's my risk/reward?**")
            per = s["entry"] - s["stops"]["Normal"]["v"]; sh = int(acct * rp / per) if per > 0 else 0
            st.metric("Risk/reward (balanced entry, normal stop)", f"{s['rr']:.1f}")
            st.write(f"Entry {s['entry']:.2f} · stop {s['stops']['Normal']['v']:.2f} · target {s['tp']:.2f}")
            st.write(f"Size at {rp:.2%} risk: **{sh:,} shares** (${sh * s['entry']:,.0f}, {sh * s['entry'] / max(acct, 1):.0%} of account)")
        st.caption("Entries combine swing-low support, Fibonacci retracements of the 52-week swing, the 50/200-day averages, volume-profile POC and "
                   "high-volume nodes, and ATR bands. Each entry's stop keeps the balanced entry's stop distance. Model estimates, not advice.")
        if st.button(f"Add {s['t']} to portfolio"): ss.portfolio[s["t"]] = ss.portfolio.get(s["t"], 0) or 1.0; st.success("Added.")

    with t2:
        st.subheader("Portfolio")
        if not ss.portfolio:
            ss.portfolio = {x["t"]: 1.0 for x in U[:8]}
            st.caption("Starting with a sample: the eight top-ranked names, equal weight.")
        pdf = pd.DataFrame({"Ticker": list(ss.portfolio), "Weight": list(ss.portfolio.values())})
        pdf = st.data_editor(pdf, num_rows="dynamic", width="stretch", key="port_ed",
                             column_config={"Ticker": st.column_config.SelectboxColumn(options=sorted(BY)), "Weight": st.column_config.NumberColumn(min_value=0.0, step=1.0)})
        ss.portfolio = {r.Ticker: float(r.Weight or 0) for r in pdf.dropna().itertuples() if r.Ticker in BY}
        H = [(BY[t], w) for t, w in ss.portfolio.items() if w > 0]
        tw = sum(w for _, w in H) or 1; H = [(s, w / tw) for s, w in H]
        if H:
            def wavg(f, okf=lambda s: True):
                h = [(s, w) for s, w in H if okf(s)]; ww = sum(w for _, w in h); return sum(w * f(s) for s, w in h) / ww if ww else None
            pes = [(s, w) for s, w in H if engine.ok(s.get("pe")) and s["pe"] > 0]
            hpe = sum(w for _, w in pes) / sum(w / s["pe"] for s, w in pes) if pes else None
            er = lambda s: (s.get("divy") or 0) + min(0.25, s.get("g5") if engine.ok(s.get("g5")) else s["growth"]) + (max(-0.3, min(0.3, s["iv"] / s["price"] - 1)) / 3 if engine.ok(s.get("iv")) else 0)
            m = st.columns(6)
            m[0].metric("Portfolio score", f"{wavg(lambda s: s['score']):.0f}"); m[1].metric("Average P/E (harmonic)", fmt_n(hpe, 1))
            m[2].metric("Average ROIC", fmt_pct(wavg(lambda s: s["roic"], lambda s: engine.ok(s.get("roic")))))
            m[3].metric("Average growth (est.)", fmt_pct(wavg(lambda s: s["g5"], lambda s: engine.ok(s.get("g5")))))
            m[4].metric("Expected return / yr (est.)", fmt_pct(wavg(er))); m[5].metric("Weighted beta", fmt_n(wavg(lambda s: s.get("beta") or 1)))
            c1, c2 = st.columns(2)
            sec = pd.Series({s["sector"]: 0.0 for s, _ in H})
            for s, w in H: sec[s["sector"]] += w
            with c1:
                st.markdown("**Sector diversification**")
                st.bar_chart(sec.sort_values(ascending=False) * 100, color=VERM, horizontal=True, y_label="% of portfolio")
            with c2:
                st.markdown("**Risk concentration**")
                top = max(w for _, w in H); hhi = sum(w * w for _, w in H)
                st.markdown(f"- Largest position {top:.0%}" + (" (over 25%)" if top > .25 else "") +
                            f"\n- Largest sector {sec.idxmax()} at {sec.max():.0%}" + (" (over 40%)" if sec.max() > .4 else "") +
                            f"\n- Effective number of positions (1 ÷ HHI): {1/hhi:.1f} of {len(H)}"
                            f"\n- {sum(s['rating'] == 'Avoid' for s, _ in H)} rated Avoid; {sum(s['price'] < s['ma200'] for s, _ in H)} below their 200-day average"
                            f"\n- Weighted risk score {wavg(lambda s: s['risk'] if engine.ok(s.get('risk')) else 50):.0f} / 100 (100 = safest)")
            st.caption("Expected return (estimated) = dividend yield + growth estimate (capped 25%) + one third of the gap to intrinsic value (capped ±30%). Not a forecast.")
            st.download_button("Download portfolio (JSON)", json.dumps(ss.portfolio), "portfolio.json")
        up = st.file_uploader("Load a saved portfolio", type="json", key="pup")
        if up: ss.portfolio = json.load(up); st.rerun()

    with t3:
        st.subheader("Alerts")
        st.caption("Checked against live data on every refresh (turn on auto-refresh in the sidebar). Alerts live in this browser session; download them to keep them, "
                   "or put them in alerts.json in the repo so the scheduled GitHub Action watches them and opens an issue (GitHub emails you) when one fires.")
        TYPES = {"zone": "Enters buy zone", "under": "Becomes undervalued (discount ≥ x%)", "break": "Breaks resistance", "score": "Score exceeds x", "det": "Fundamentals deteriorate (quality falls x points)"}
        c = st.columns([2, 3, 1, 1])
        at = c[0].selectbox("Stock", ["*"] + sorted(BY), format_func=lambda t: "Any stock" if t == "*" else t)
        ty = c[1].selectbox("When", list(TYPES), format_func=TYPES.get)
        x = c[2].number_input("x", value=15.0)
        if c[3].button("Add alert", type="primary"):
            ss.alerts.append(dict(t=at, type=ty, x=x, q0={t: BY[t]["quality"] for t in BY}, created=data.now_utc()))
        if not ss.alerts:
            ss.alerts = [dict(t="NVDA", type="zone", x=0, q0={}, created="sample"), dict(t="*", type="score", x=cfg.strong, q0={}, created="sample")]
        from vmrank.alerts import evaluate
        hits = evaluate(ss.alerts, U)
        st.dataframe(pd.DataFrame(hits), hide_index=True, width="stretch")
        st.download_button("Download alerts (JSON)", json.dumps([{k: v for k, v in a.items() if k != "q0"} for a in ss.alerts], indent=1), "alerts.json")
        if st.button("Clear alerts"): ss.alerts = []; st.rerun()
        st.markdown("#### Live signals")
        sig = {"In the buy zone": [s["t"] for s in U if s["in_buy_zone"]], "Undervalued by 20%+": [s["t"] for s in U if engine.ok(s.get("mos")) and s["mos"] >= .2],
               "Breaking resistance": [s["t"] for s in U if s["breakout"]], "Strong Buy or better": [s["t"] for s in U if s["rating"] in ("Exceptional", "Strong Buy")],
               "Sales and EPS shrinking": [s["t"] for s in U if engine.ok(s.get("salesg")) and s["salesg"] < 0 and engine.ok(s.get("eps_next")) and engine.ok(s.get("eps_ttm")) and s["eps_next"] < s["eps_ttm"]]}
        cols = st.columns(len(sig))
        for col_, (k, v) in zip(cols, sig.items()):
            col_.markdown(f"**{k}** ({len(v)})  \n" + (", ".join(v) or "None"))

st.divider()
st.caption("Data: Yahoo Finance via yfinance (prices, fundamentals, institutional holders, earnings dates); Damodaran (risk-free rate, ERP). "
           "Scores are relative ranks within this universe. Not investment advice.")
