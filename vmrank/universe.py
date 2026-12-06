"""Stock universe: liquid US-listed large caps, including the names from the earlier research."""
UNIVERSE = (
    "NVDA AMD TSLA AMZN PLTR META GS C ASML GOOG MSFT V AAPL AVGO ORCL CRM ADBE NFLX INTC QCOM TXN MU AMAT LRCX "
    "KLAC CSCO IBM NOW UBER JPM BAC WFC MS MA AXP BRK-B UNH LLY JNJ MRK ABBV PFE TMO ISRG XOM CVX COP WMT COST HD "
    "MCD NKE SBUX PG KO PEP DIS CAT DE GE HON LMT RTX BA LIN NEE TSM"
).split()

# S&P 500 total return (SPY), Nasdaq-100 total return (QQQ), FTSE 100 price index (GBP)
BENCHMARKS = {"SPY": "S&P 500 (SPY)", "QQQ": "Nasdaq-100 (QQQ)", "^FTSE": "FTSE 100 (price, GBP)"}
