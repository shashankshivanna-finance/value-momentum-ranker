"""Scheduled watch: evaluate alerts.json against live data and write triggered alerts to alerts_report.md.

Run by .github/workflows/alerts.yml on weekdays; the workflow opens a GitHub issue when something fires.
"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vmrank import data, engine, pipeline
from vmrank.alerts import evaluate

root = Path(__file__).resolve().parent.parent
alerts = json.loads((root / "alerts.json").read_text())
rf, erp = float(os.environ.get("RISK_FREE", 0.0496)), float(os.environ.get("ERP", 0.0462))
U = pipeline.build(data.live_daily(), data.live_fundamentals(), rf, erp, engine.Config())
hits = [r for r in evaluate(alerts, U) if r["Status"] == "Triggered"]
out = root / "alerts_report.md"
if hits:
    lines = [f"Value + Momentum alerts, {data.now_utc()}", "", "| Stock | Rule | Detail |", "|---|---|---|"]
    lines += [f"| {h['Stock']} | {h['Rule']} | {h['Detail']} |" for h in hits]
    out.write_text("\n".join(lines))
print(f"{len(U)} stocks scored, {len(hits)} alerts triggered")
