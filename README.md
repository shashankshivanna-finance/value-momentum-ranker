# Value + Momentum Ranker

A live stock-ranking app built with Streamlit. A daily **whole-market scan** scores every liquid US-listed stock on **Value (35%)**, **Quality (25%)**, **Momentum (20%)**, **Financial health (10%)** and **Technical setup (10%)**, adds a 0–100 **risk score** (100 = safest), and keeps the **top 60** as your working shortlist. The app re-scores that shortlist on live prices every 5 minutes and turns each name into a trade plan, and an email alert watch runs every 15 minutes in market hours.

- **1 · Discover**: Value × Momentum map, screener, Best Opportunities (ranked by score, margin of safety or risk/reward), backtester against the S&P 500, Nasdaq-100 and FTSE 100.
- **2 · Analyze**: comparison table of the stocks you tick in Discover; click one for dropdown sections with each metric's percentile, an institutional accumulation score, an intrinsic value matched to the sector, and a generated thesis. Weights and rating thresholds can be edited.
- **3 · Act**: aggressive, balanced and conservative entry zones; tight, normal and wide stops; risk/reward and position sizing; portfolio mode; alerts.

## Specification

### Universe: whole-market scan → top-60 shortlist

`scripts/scan_market.py`, run by `.github/workflows/scan.yml` every weekday at 22:15 UTC (after the US close) and on demand:

1. **Listings**: every US-listed common stock and ADR in Nasdaq Trader's symbol directory (Nasdaq, NYSE, NYSE American, NYSE Arca, Cboe BZX, IEX), roughly 6,000 names. ETFs, test issues, warrants, units, rights, preferreds, notes and SPAC shells are excluded.
2. **Liquidity floor**: last price ≥ $5 and 20-day average dollar volume ≥ $20M, which leaves about 1,200–1,800 names. The 1,500 most liquid are scanned (`MAX_SCAN`).
3. **Data**: two years of daily prices for every scanned name, plus Yahoo fundamentals and annual financial statements (for Altman Z, Piotroski F, interest coverage, margin stability and cash-flow metrics). These are cached for 7 days, so after the first run each daily scan refreshes only about a fifth of the market.
4. **Score**: every name gets the full model below (statements included), with each metric ranked as a percentile across the **whole scanned market**.
5. **Shortlist**: the top 180 candidates get full fundamentals (13F holder changes, earnings surprise, growth estimates) and are re-scored against the market. The top **60** by overall score become the shortlist.

The results are committed to `data/shortlist.json` (names, scores, fundamentals) and `data/market_ref.json` (the market-wide metric values). Streamlit Cloud redeploys on the commit. The app and the alert watch then use the shortlist, and they keep ranking it against the market reference, so the scores mean the same thing as in the scan.

The first scan takes 20–40 minutes, mostly fetching fundamentals. Later scans take about 10–15 minutes. If Yahoo throttles the run, the scan stops and the previous shortlist stays in place. Before the first scan the app falls back to 67 large caps (`vmrank/universe.py`). A sidebar toggle adds the earlier research names (NVDA, AMD, TSLA, AMZN, PLTR, META, GS, C, V, BRK-B, NKE, AVGO, XOM, ASML, GOOG, MSFT) next to the shortlist.

Scan settings (environment variables or flags): `SHORTLIST_SIZE` (60), `MAX_SCAN` (1500), `MIN_DOLLAR_VOLUME` (20,000,000), `--min-price` (5), `FUND_BUDGET` (1600 fundamentals fetched per run).

### Scoring

Each metric is converted to a **percentile rank across the scanned market**, from 0 (worst) to 100 (best). A pillar's score is the average of its metrics' ranks. An optional sector-neutral mode averages the market rank with the rank inside the stock's own sector.

**Overall score = 35% Value + 25% Quality + 20% Momentum + 10% Financial health + 10% Technical setup.** If a pillar has no data, it drops out and the others are re-weighted. You can change the weights in the app.

| Pillar | Weight | Metrics (better direction) | Notes |
|---|---|---|---|
| **Value** | 35% | P/E ↓, PEG ↓, P/B ↓, EV/EBITDA ↓, FCF yield ↑ | A loss-maker (no positive multiple) scores 0 on that metric. EV/EBITDA is skipped for financials. |
| **Quality** | 25% | ROE ↑, ROIC ↑, ROA ↑, operating-margin stability ↑ | Stability = standard deviation of yearly operating margin over the last 4 fiscal years (lower = more stable). ROA is skipped for financials. ROIC = operating income × (1 − 21%) ÷ (debt + equity − cash). |
| **Momentum** | 20% | 6-month return ↑, 12-month return ↑, RS rating ↑ | Equal weights. RS = 0.4 × 3-month + 0.2 × 6-month + 0.2 × 9-month + 0.2 × 12-month return, ranked 1–99. |
| **Financial health** | 10% | Altman Z-Score ↑, Piotroski F-Score ↑, Debt/Equity ↓, Interest coverage ↑ | Banks and insurers use Piotroski only, because Altman Z, D/E and coverage are not meaningful for them. |
| **Technical setup** | 10% | RSI, price vs 50-day MA, price vs 200-day MA, golden/death cross, support/resistance | Equal weights; see below. |

**Ratings**

| Rating | Overall score |
|---|---|
| Exceptional | 90–100 |
| Strong Buy | 80–89 |
| Buy | 70–79 |
| Watchlist | 60–69 |
| Avoid | < 60 |

Because every metric is a percentile, an average stock scores about 50. Most of the market therefore lands in Avoid by design, and only stocks that are strong on most pillars at once reach 80+.

**Financial health formulas** (from the last annual statements):
- *Altman Z* = 1.2 × working capital/TA + 1.4 × retained earnings/TA + 3.3 × EBIT/TA + 0.6 × market cap/total liabilities + 1.0 × sales/TA. Zones: > 3 safe, 1.8–3 grey, < 1.8 distress.
- *Piotroski F* (0–9): the number of these tests passed in the latest fiscal year vs the prior one:
  - positive net income
  - positive operating cash flow
  - ROA up
  - cash flow > net income
  - long-term debt/assets down
  - current ratio up
  - no new shares
  - gross margin up
  - asset turnover up

  If one or two tests lack data, the score is scaled to 9.
- *Interest coverage* = EBIT ÷ interest expense, capped at 100×.

**Technical setup components** (each 0–100):

| Component | Scoring |
|---|---|
| RSI(14) | Level (best at 50–70; penalised below 30 or above 80) blended with its 20-day change |
| Price vs 50-day MA | 100 if above, else 0 |
| Price vs 200-day MA | 100 if above, else 0 |
| Golden/death cross | golden cross in the last 60 days 100 · 50-day above 200-day 80 · 50-day below 200-day 20 · death cross in the last 60 days 0 |
| Support/resistance | breakout above the prior 6-month resistance = 100; otherwise 90 × (resistance − price) ÷ (resistance − nearest support), so more room to run scores higher |

### Risk score (0–100, 100 = safest)

The risk score is shown next to every stock and used for position sizing. **It is not part of the overall rank.**

| Block | Weight | Metrics (safer direction) |
|---|---|---|
| Financial risk | 40% | Debt/Equity ↓, Interest coverage ↑, Current ratio ↑ (all skipped for financials) |
| Business quality | 30% | ROIC ↑, ROA ↑ (skipped for financials), operating-margin stability ↑ |
| Price risk | 15% | Beta ↓, 1-year annualised volatility ↓, 1-year max drawdown ↓ |
| Earnings quality | 15% | FCF conversion (FCF ÷ net income) ↑, operating cash-flow growth (yr/yr) ↑ |

**Sizing:** in 3 · Act, the base risk-per-trade is multiplied by 0.5 + risk score ÷ 100. The riskiest stocks get half the risk budget and the safest get 1.5×. Shares = account × adjusted risk % ÷ (entry − stop).

### Institutional Accumulation Model (0–100, shown, not ranked)

| Signal | Weight | Source |
|---|---|---|
| Rising institutional ownership | 35% | Position change of the top holders in their latest 13F filings, weighted by stake (lags up to a quarter) |
| Above-average volume | 25% | Up/down volume over 50 days (15%) and 20-day vs 100-day volume (10%, halved if the last month's return is negative) |
| Price breaking resistance | 20% | 100 if the close is above the highest swing high of the prior 6 months, otherwise scaled by distance in ATRs |
| Positive earnings revisions | 20% | **Proxy**: last EPS surprise (10%) and forward vs trailing EPS (10%). Free data has no revision history. |

### Intrinsic value (estimated)

Cost of equity = risk-free rate + β (capped 0.8–1.8) × ERP. The method is matched to the sector:

| Group | Method |
|---|---|
| Default (tech, consumer, industrials, healthcare equipment) | Two-stage FCF DCF: growth = blend of consensus EPS growth and sales growth (capped −5% to 25%) for 5 years, fading linearly to 3% terminal growth by year 10, less net debt |
| Banks, brokers, AXP, Berkshire | Excess Returns: book value + PV of (ROE − Ke) × book, with ROE fading to Ke over 10 years |
| Energy (XOM, CVX, COP) | EBITDA × 6.5 mid-cycle multiple less net debt (**EV/DACF proxy**) |
| Pharma (LLY, JNJ, MRK, ABBV, PFE) | FCF DCF (**rNPV proxy**: free data has no pipeline detail) |
| Conglomerates and diversified tech (GOOG, AMZN, MSFT, GE, HON) | FCF DCF (**SOTP proxy**: free data has no segment detail) |
| Captive finance, utilities, negative FCF (DE, NEE, BA, …) | Equity DCF on forward EPS at 80% cash conversion |

**Margin of safety** = 1 − price ÷ intrinsic value.

### Entry Point Engine

The engine collects candidate support levels below the price: swing lows (5-bar pivots over 1 year), Fibonacci 38.2/50/61.8% of the 52-week swing, the 50-day and 200-day MAs, the volume-profile point of control and top-5 high-volume nodes (30 bins, 1 year), and the 52-week low.

| Entry | Rule |
|---|---|
| Aggressive | From the nearest support within 1 ATR up to the last price (or ½ ATR band) |
| Balanced | Level closest to price − 1.5 ATR, searched 0.75–3 ATR below; prefers 50-day MA, Fib 38.2% or swing lows; zone = level ± 0.35 ATR |
| Conservative | Level closest to price − 3.5 ATR, searched 2.25–6 ATR below; prefers 200-day MA, Fib 61.8%, POC or swing lows; zone = level ± 0.35 ATR |

The app shows which levels converge at each zone.

### Stop Loss Engine (relative to the balanced entry)

| Stop | Rule |
|---|---|
| Tight | Just below the nearest swing low within 1 ATR, else entry − 1 ATR |
| Normal | Next swing low more than 1.5 ATR below, minus ¼ ATR (if within 3 ATR), else entry − 2 ATR |
| Wide | Major swing low 2.5–4.5 ATR below, minus ¼ ATR, else entry − 3 ATR |

**Target** = intrinsic value, capped at the higher of the 52-week high and the analyst mean target. If the price is already above value, the target is the next resistance (or the 52-week high).
**Risk/reward** = (target − balanced entry) ÷ (balanced entry − normal stop).
**Buy zone** = price between the normal stop and the top of the balanced zone + ½ ATR.
**Position size** = account × risk % ÷ (entry − stop).

### Investment thesis

Generated for every stock from its own numbers, not from news, in six sections: *Why it is attractive* (top-ranked metrics, ROIC vs cost of equity, growth); *Why it may be mispriced* (discount to value, PEG < 1, forward P/E vs sector median, recent underperformance against intact quality, institutional buying); *Key risks* (valuation, expectations, leverage, beta, trend, death cross, earnings miss, method caveats); *Potential catalysts* (next earnings date, a near golden cross, a resistance level, analyst target); *Technical outlook*; and *Fundamental outlook*.

The technical outlook treats high or low RSI differently depending on valuation. High RSI on an undervalued stock reads as momentum confirming a re-rating. High RSI on an overvalued stock reads as momentum running ahead of value, with mean-reversion risk. Oversold on an undervalued stock is a value setup that should wait for a base. Oversold on an overvalued stock is not a buy signal.

### Portfolio mode

Holdings and weights can be edited, and portfolios can be saved and loaded as JSON. The page shows: portfolio score (weighted overall score), sector diversification, average P/E (harmonic), average ROIC, average growth rate, risk concentration (largest position, largest sector, effective number of positions = 1 ÷ HHI, Avoid-rated and below-200-day holdings), weighted beta and risk score, and an expected return estimate. The estimate is dividend yield + growth (capped 25%) + ⅓ of the gap to intrinsic value (capped ±30%).

### Backtesting module

Build a screen from any metric with `>` or `<` (for example ROIC > 15, PEG < 1.5, Debt/Equity < 0.5). The matching stocks are held equal-weight with monthly rebalancing over 1, 3, 5 and 10 years. Optional point-in-time trend filters: price above its 10-month average, and positive 12-1 month return. Benchmarks are the S&P 500 (SPY total return), Nasdaq-100 (QQQ total return) and FTSE 100 (price index in GBP). The page reports total return, annualised return, maximum drawdown, and Sharpe ratio (risk-free rate 2.3%/yr, roughly the average 3-month T-bill rate for 2016–2026). **The selection is simulated**: it uses today's fundamentals on today's large caps, so results carry look-ahead and survivorship bias.

### Alert system

The app has five rule types: enters buy zone, becomes undervalued (discount ≥ x%), breaks resistance, exceeds a target score, and fundamentals deteriorate (quality falls x points, or forward EPS below trailing while sales shrink). Rules can target one stock or all stocks (`*`). In the app they are checked on every refresh. The scheduled GitHub Action checks them every 15 minutes in market hours and emails new triggers (see below).

### Rally & Rebound (Discover tab)

The daily scan also runs four rule-based lists over **every scored stock** (about 1,400), not just the shortlist, and writes them to `data/rally_rebound.json` with 30 days of history. The rules come from the research on mean reversion, volatility regimes and momentum (sources in the app's "Rules and research" panel); thresholds live in `vmrank/rally.py`.

| List | Rules (all must pass) | Sorted by |
|---|---|---|
| Pullback in an uptrend | close > 200-day MA · RSI(2) ≤ 10 or 20-day z-score ≤ −2 · Piotroski ≥ 5, Altman Z ≥ 1.8 (non-financials), FCF > 0 | most stretched (20-day z) |
| Deep-value rebound (higher risk) | ≥ 25% below the 52-week high and below the 200-day MA · RSI(14) < 30 in the last 10 days and close back above the 10-day MA · Value ≥ 70, Health ≥ 60 | Value score |
| Momentum leader | close > 50-day > 200-day MA, 200-day rising over 20 days · 12-1 return in the top 20% · within 10% of the 52-week high · FCF > 0, Value not in the bottom 10% | 12-1 return ÷ 1-year volatility |
| Volatility shock | ATR(14) ÷ ATR(100) ≥ 1.5 or 20-day vol ÷ 1-year vol ≥ 1.5 | ATR ratio |

Flags shown beside each name: *capitulation volume* (a down day on ≥ 2× the 20-day average volume in the last 3 sessions), *turning up* (close above the prior day's high), *squeeze* (Bollinger bandwidth at a 6-month low), *extended* (≥ 20% above the 50-day MA or RSI(14) > 80).

**Market regime banner** (live SPY and VIX, falling back to the scan's values): *Rally* = SPY above its 200-day MA and VIX < 20 (lean on momentum, value as a guardrail) · *Caution* = SPY below its 200-day MA or VIX 20–30 · *Panic / rebound* = VIX > 30 or SPY ≥ 15% below its 52-week high (momentum crash risk; the rebound lists lead).

**New today** lists the names that joined a list since the previous scan. A toggle re-runs the same rules on the shortlist with live prices.

### Three layers

| Layer | Question | Pages |
|---|---|---|
| 1 · Discover | Which stocks meet my criteria? | Value × Momentum map, Top 10, screener, Best Opportunities, Backtest, Rally & Rebound |
| 2 · Analyze | Why do they meet my criteria? | Table of the stocks ticked in the Discover screener (or the whole shortlist): price, score, V/Q/M, accumulation, risk, intrinsic value, discount to fair value. Click a row for expandable sections below it: price chart, value/quality/momentum/accumulation breakdowns, intrinsic value, the six thesis sections, trade plan summary. Plus Method & weights. |
| 3 · Act | Where do I enter, where's my stop, what's my risk/reward? | Trade plan with chart, entries, stops, R/R and sizing; Portfolio; Alerts |

## Project structure

```
app.py                     Streamlit UI (three layers)
vmrank/engine.py           technicals, intrinsic value, scoring, entry/stop engine, thesis, backtest
vmrank/data.py             yfinance data layer + snapshot fallback
vmrank/pipeline.py         joins prices and fundamentals, re-prices multiples, scores
vmrank/alerts.py           alert rules (shared by app and scheduled watch)
vmrank/universe.py         fallback 67-name universe and benchmarks
vmrank/market.py           US listings, chunked downloads, liquidity filter
vmrank/rally.py            Rally & Rebound signals, lists, market regime, new-today history
scripts/scan_market.py     whole-market scan → data/shortlist.json, data/market_ref.json, data/rally_rebound.json
.github/workflows/scan.yml daily scan, commits the shortlist
data/                      shortlist + market reference (from the scan); snapshot from the 4 Dec 2026 close (fallback)
scripts/check_alerts.py    scheduled alert check + email
scripts/make_snapshot.py   rebuilds the fundamentals snapshot from a Finviz dump
alerts.json                rules watched by the GitHub Action
.github/workflows/alerts.yml
```

## Known limitations

- Within a day the shortlist is fixed. A stock that newly qualifies joins at the next scan, after the close.
- The market reference is refreshed by each scan, so momentum percentiles compare live values with market values from the last close.

- Yahoo data through yfinance is unofficial and can be rate-limited. If some stocks fail, the app uses the snapshot for them and says so.
- Yahoo quotes can lag by a few minutes during market hours.
- The institutional ownership change covers the top holders' latest 13F filings only.
- Earnings revisions, rNPV, SOTP and EV/DACF are proxies, because free data lacks the inputs. They are labelled in the app.

## Data

- Prices, fundamentals, institutional holders and earnings dates come from Yahoo Finance through `yfinance`. Prices are cached for 5 minutes and fundamentals for 6 hours. On every refresh, valuation multiples are rescaled to the live price.
- The risk-free rate (4.96%) and ERP (4.62%) are Damodaran's figures for 1 Dec 2026. To override them, add `RISK_FREE` and `ERP` to the app's secrets.
- If Yahoo can't be reached, the app falls back to `data/` (a snapshot from the 4 Dec 2026 close) and shows a banner saying so.
- Intrinsic values, entries, stops, targets, expected returns and the earnings-revision factor are **model estimates**. Backtest selection is **simulated**: it applies today's fundamentals to past prices, so the results carry look-ahead and survivorship bias.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Go to https://share.streamlit.io and sign in with GitHub.
2. Click **Create app**, choose this repository, branch `main`, main file `app.py`.
3. Optional: under **Advanced settings → Secrets**, add `RISK_FREE = 0.0496` and `ERP = 0.0462`.
4. Deploy. The first load takes about a minute while fundamentals for the shortlist are pulled. After that, loads take seconds.
5. Run **Actions → Market scan → Run workflow** once to build the first shortlist; after that it runs every weekday.

A private repository works with Streamlit Cloud once you grant it access to private repos.

## Scheduled alert watch (email)

`.github/workflows/alerts.yml` runs **every 15 minutes during US market hours** (09:30–16:45 New York time, weekdays; the cron fires 13:00–21:59 UTC and the script skips runs outside that window). Each run:

1. pulls live prices for the 60 shortlisted stocks; fundamentals are refreshed at most once every 20 hours and cached between runs;
2. rescores the universe and checks your alert rules;
3. **emails only new triggers**. An alert that keeps triggering is not re-sent; once it clears it re-arms and will email again next time it fires.

Because this repository is public, the Actions log prints only counts, never tickers or rules, and the rules can be kept in a secret.

### Setup (once)

In the repository go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Value |
|---|---|
| `GMAIL_USER` | the Gmail address that sends the alerts |
| `GMAIL_APP_PASSWORD` | a Gmail **app password** for that account (Google Account → Security → 2-Step Verification → App passwords). Not your normal password. |
| `ALERT_EMAIL_TO` | where alerts go (can be the same address) |
| `ALERT_RULES` | *optional* your rules as JSON (format below). If unset, the public `alerts.json` is used. |

Optional repository **variables** `RISK_FREE` and `ERP` override the 4.96% / 4.62% defaults.

To test, open **Actions → Scheduled alert watch → Run workflow**, tick *Run even outside market hours*, and run it.

### Rule format

```json
[
  {"t": "NVDA", "type": "zone",  "x": 0},
  {"t": "META", "type": "under", "x": 10},
  {"t": "*",    "type": "score", "x": 80}
]
```

| type | fires when | x |
|---|---|---|
| `zone` | price enters the buy zone | – |
| `under` | discount to intrinsic value ≥ x% | percent |
| `break` | price closes above resistance | – |
| `score` | overall score > x | score |
| `det` | forward EPS below trailing while sales shrink (in the app, also: quality score falls x points since the alert was created) | points |

`"t": "*"` watches every stock. GitHub may start scheduled runs a few minutes late; public repositories have no Actions minute limit.

Not investment advice.
