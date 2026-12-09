"""Scheduled alert watch: score the shortlist on live data, check alert rules, email new triggers.

Run by .github/workflows/alerts.yml every 15 minutes during US market hours and once after the close.

Because the repository is public, nothing about the rules or the triggered stocks is printed to the
Actions log; only counts are. Rules come from the ALERT_RULES secret (JSON) when it is set, else
from alerts.json. Email goes through Gmail SMTP with an app password (secrets GMAIL_USER,
GMAIL_APP_PASSWORD, ALERT_EMAIL_TO).

State kept between runs in .alert_cache/ (restored by actions/cache, never committed):
  fundamentals.json  refreshed once every 20 hours, so intraday runs only pull prices
  sent.json          alerts already emailed; an alert re-arms once it stops triggering
"""
from __future__ import annotations

import json
import os
import smtplib
import sys
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vmrank import data, engine, pipeline  # noqa: E402
from vmrank.alerts import evaluate  # noqa: E402

CACHE = ROOT / ".alert_cache"
FUND_MAX_AGE = 20 * 3600


def market_window(now: datetime) -> bool:
    """True on weekdays from 09:30 to 16:45 New York time (covers the open and the after-close run)."""
    if now.weekday() >= 5:
        return False
    return (9, 30) <= (now.hour, now.minute) <= (16, 45)


def load_rules() -> list[dict]:
    raw = os.environ.get("ALERT_RULES", "").strip()
    return json.loads(raw) if raw else json.loads((ROOT / "alerts.json").read_text())


def universe() -> tuple[list[str], dict, list | None]:
    """The scan's shortlist (with its stored fundamentals and market reference), or the original 67 before the first scan."""
    sl = data.load_shortlist()
    if sl:
        return sl["tickers"], sl.get("fundamentals", {}), data.load_market_ref()
    from vmrank.universe import UNIVERSE
    return list(UNIVERSE), data.snapshot_fundamentals(), None


def load_fundamentals(tickers: list[str], stored: dict) -> dict:
    f = CACHE / "fundamentals.json"
    if f.exists() and time.time() - f.stat().st_mtime < FUND_MAX_AGE:
        cached = json.loads(f.read_text())
        if set(tickers) <= set(cached):
            return {t: cached[t] for t in tickers}
    fund = data.live_fundamentals(tickers)
    if len(fund) < len(tickers) * 0.6:  # Yahoo throttled us: use what the scan stored
        return {t: stored[t] for t in tickers if t in stored} | fund
    f.write_text(json.dumps(fund))
    return fund


def send_email(hits: list[dict], when: str) -> None:
    user, pw, to = os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD"), os.environ.get("ALERT_EMAIL_TO")
    if not (user and pw and to):
        print("Email secrets are not set; skipping send.")
        return
    msg = EmailMessage()
    names = ", ".join(sorted({h["Stock"].split(" ")[0] for h in hits}))
    msg["Subject"] = f"Value + Momentum alert: {names}"
    msg["From"], msg["To"] = user, to
    lines = [f"{len(hits)} new alert(s), {when}", ""] + [f"- {h['Stock']}: {h['Rule']} ({h['Detail']})" for h in hits]
    lines += ["", "Model estimates, not investment advice."]
    msg.set_content("\n".join(lines))
    rows = "".join(f"<tr><td><b>{h['Stock']}</b></td><td>{h['Rule']}</td><td>{h['Detail']}</td></tr>" for h in hits)
    msg.add_alternative(f"<p>{len(hits)} new alert(s), {when}</p><table cellpadding='6' style='border-collapse:collapse'>"
                        f"<tr><th align='left'>Stock</th><th align='left'>Rule</th><th align='left'>Detail</th></tr>{rows}</table>"
                        "<p style='color:#888'>Model estimates, not investment advice.</p>", subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(user, pw)
        s.send_message(msg)


def main() -> None:
    ny = datetime.now(ZoneInfo("America/New_York"))
    if not market_window(ny) and os.environ.get("FORCE_RUN") != "1":
        print("Outside US market hours; nothing to do.")
        return
    CACHE.mkdir(exist_ok=True)
    rf, erp = float(os.environ.get("RISK_FREE") or 0.0496), float(os.environ.get("ERP") or 0.0462)
    tickers, stored, ref = universe()
    U = pipeline.build(data.live_daily(tickers), load_fundamentals(tickers, stored), rf, erp, engine.Config(), ref=ref)
    triggered = [r for r in evaluate(load_rules(), U) if r["Status"] == "Triggered"]
    key = lambda r: f"{r['Stock']}|{r['Rule']}"
    sent_f = CACHE / "sent.json"
    sent = set(json.loads(sent_f.read_text())) if sent_f.exists() else set()
    now_keys = {key(r) for r in triggered}
    new = [r for r in triggered if key(r) not in sent]
    if new:
        send_email(new, ny.strftime("%a %d %b %Y, %H:%M New York time"))
    # keep only alerts that are still triggering, so one that clears and comes back emails again
    sent_f.write_text(json.dumps(sorted(now_keys)))
    print(f"{len(U)} stocks scored; {len(triggered)} alerts triggering; {len(new)} new, emailed.")


if __name__ == "__main__":
    main()
