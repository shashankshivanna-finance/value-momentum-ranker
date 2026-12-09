"""Convert a Finviz snapshot dump (vm_fundamentals.json) into data/snapshot_fundamentals.json (fallback data)."""
import json, sys
src, out = sys.argv[1], sys.argv[2]
f = json.load(open(src)); K = f["K"]

def num(s):
    if s is None: return None
    s = s.strip().replace(",", "")
    if s in ("", "-"): return None
    s = s.split(" ")[0]; m = 1
    if s.endswith("%"): s, m = s[:-1], 0.01
    elif s[-1:] in "BMKT": m = {"B": 1e9, "M": 1e6, "K": 1e3, "T": 1e12}[s[-1]]; s = s[:-1]
    try: return float(s) * m
    except ValueError: return None

res = {}
for row in f["rows"]:
    t = row[0]; o = dict(zip(K, row[1:])); g = lambda k: num(o.get(k))
    mcap, pfcf = g("Market Cap"), g("P/FCF")
    div = o.get("Dividend TTM") or ""
    sec = o["_sec"].strip()
    res[t] = dict(t=t, name=o["_title"].split(" - ", 1)[-1], sector="Financial" if t in ("V", "MA") else sec,
                  mcap=mcap, ev=g("Enterprise Value"), shares=g("Shs Outstand"), pe=g("P/E"), fpe=g("Forward P/E"), peg=g("PEG"),
                  pb=g("P/B"), evebitda=g("EV/EBITDA"), evsales=g("EV/Sales"), fcf=(mcap / pfcf if pfcf and pfcf > 0 else None),
                  fcfy=(1 / pfcf if pfcf and pfcf > 0 else None), roic=g("ROIC"), roe=g("ROE"), roa=g("ROA"), gm=g("Gross Margin"),
                  om=g("Oper. Margin"), de=g("Debt/Eq"), salesg=g("Sales Y/Y TTM"), eps_ttm=g("EPS (ttm)"), eps_next=g("EPS next Y"),
                  inst_own=g("Inst Own"), beta=g("Beta"), target=g("Target Price"), recom=g("Recom"),
                  divy=(num(div.split("(")[-1].rstrip(")")) if "(" in div else 0), payout=g("Payout"), bvps=g("Book/sh"),
                  income=g("Income"), g5=g("EPS next 5Y"), inst_trans=g("Inst Trans"),
                  surprise=num((o.get("EPS/Sales Surpr.") or "").split(" ")[0]), next_earnings=None, last_earnings=o.get("Earnings"), _px=g("Price"), current_ratio=g("Current Ratio"))
json.dump(res, open(out, "w"), indent=0)
print(len(res))
