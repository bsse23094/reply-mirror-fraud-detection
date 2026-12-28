"""Opt-in adapter for the existing ingest and structured agents."""
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from triage import decide, openrouter


def link(row, messages):
    """Accept only prior messages explicitly referencing this transaction."""
    refs = []
    for msg in messages:
        text = msg["content"] or ""
        if not re.search(r"(?<![\w-])" + re.escape(row["id"]) + r"(?![\w-])", text):
            continue
        try:
            age = datetime.fromisoformat(row["ts"]) - datetime.fromisoformat(msg["msg_date"])
        except (TypeError, ValueError):
            continue
        if timedelta() <= age <= timedelta(hours=24):
            refs.append(msg)
    return refs


def receipts(rows, messages, budget, provider):
    by_user = defaultdict(list)
    for msg in messages:
        by_user[msg["user_biotag"]].append(msg)
    for row in rows:
        refs = link(row, by_user[row["user_biotag"]])
        case = dict(row)
        if len(refs) == 1:
            case.update(message=refs[0]["content"], message_id=refs[0]["ref"])
        result = decide(case, provider, budget=budget)
        if len(refs) > 1:
            result["evidence"]["message"] = [m["ref"] for m in refs]
            result.update(action="review", route="multiple linked messages",
                          uncertainty="instructions may conflict",
                          next_check="Reconcile instructions with the verified payee.")
        budget -= result["calls"]
        yield result


def run(budget):
    import config
    import db
    from agents.ingest import IngestAgent
    from agents.behavior import BehaviorAgent
    from agents.geo import GeoAgent

    if budget < 0 or (budget and not config.OPENROUTER_API_KEY):
        raise SystemExit("Use a nonnegative budget and configure a key for paid requests.")
    if not Path(config.DATA_DIR, "transactions.csv").is_file():
        raise SystemExit("Missing transactions.csv")
    db.init()
    IngestAgent(config.DATA_DIR).run()
    behavior = BehaviorAgent().run() or set()
    geo = GeoAgent().run() or set()
    rows = db.fetchall("""
        SELECT r.transaction_id AS id, r.user_biotag, t.ts,
               r.behavior_score AS behavior, r.geo_score AS geo
        FROM risk_scores r JOIN transactions t ON t.id=r.transaction_id
        ORDER BY t.ts, r.transaction_id
    """)
    for row in rows:
        for name, observed in (("behavior", behavior), ("geo", geo)):
            if row["id"] not in observed:
                row[name] = None
    messages = db.fetchall("""
        SELECT user_biotag, msg_date, content, 'sms/' || id AS ref FROM sms_messages
        UNION ALL
        SELECT user_biotag, msg_date, body, 'mail/' || id FROM mail_messages
    """)
    path = Path(config.OUTPUT_FILE).with_name("receipts.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as out:
        for item in receipts(rows, messages, budget, openrouter):
            print(json.dumps(item, allow_nan=False), file=out)
    temp.replace(path)
    print(f"Switchpoint: {len(rows)} receipts in {path}")
