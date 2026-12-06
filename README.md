# Value + Momentum Ranker

A live stock-ranking app built with Streamlit. It scores 67 liquid US large caps on **Value (50%)**, **Quality (20%)** and **Momentum (30%)**, ranks them, and turns each ranking into a trade plan.

- **1 · Discover**: Value × Momentum map, screener, Best Opportunities (ranked by score, margin of safety or risk/reward), backtester against the S&P 500, Nasdaq-100 and FTSE 100.
- **2 · Analyze**: tear sheet per stock with each metric's percentile, an institutional accumulation score, an intrinsic value matched to the sector, and a generated thesis. Weights and rating thresholds can be edited.
- **3 · Act**: aggressive, balanced and conservative entry zones; tight, normal and wide stops; risk/reward and position sizing; portfolio mode; alerts.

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
4. Deploy. The first load takes about a minute while fundamentals for all 67 stocks are pulled. After that, loads take seconds.

A private repository works with Streamlit Cloud once you grant it access to private repos.

## Scheduled alert watch

`.github/workflows/alerts.yml` runs at 21:30 UTC on weekdays. It scores the universe on live data and checks the rules in `alerts.json`. When a rule fires, it opens a GitHub issue, and GitHub emails you about it. To change what is watched, edit `alerts.json`. Rule types:

| type | fires when | x |
|---|---|---|
| `zone` | price enters the buy zone | – |
| `under` | discount to intrinsic value ≥ x% | percent |
| `break` | price closes above resistance | – |
| `score` | composite score > x | score |
| `det` | quality score falls by x points, or sales and EPS both shrink | points |

Use `"t": "*"` to watch every stock. You can also run the watch by hand from the **Actions** tab.

Not investment advice.
