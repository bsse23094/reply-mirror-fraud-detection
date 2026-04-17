"""
CommsRiskAgent (LLM-based): Classifies SMS and email messages for fraud risk.

Strategy:
  - Group messages by user (already linked during ingest).
  - For each user: build a combined message digest (up to 15 messages).
  - One LLM call per user — cached by content hash.
  - Also extracts phishing susceptibility from the user's profile description.
  - Updates risk_scores.comms_score for ALL transactions belonging to that user.
  - Users with no messages receive comms_score = 0 (no evidence).

Model: google/gemini-2.5-flash-lite (primary), gpt-4o-mini (fallback).
"""
import json
from collections import defaultdict

import config
import db
import llm
from agents.base import Agent


_PROMPT_TEMPLATE = """\
You are a financial fraud detection analyst. Review the following communications \
received by a bank customer and assess the fraud risk.

CUSTOMER PROFILE (phishing susceptibility: {phishing_pct}%):
The customer has been described as having approximately {phishing_pct}% likelihood \
of clicking on phishing links.

COMMUNICATIONS RECEIVED:
{messages}

Analyze whether any of these messages indicate:
- Phishing attempts (fake bank/service alerts)
- Urgency manipulation (act now or lose money)
- Impersonation of trusted entities
- Money mule recruitment
- Social engineering

Return ONLY valid JSON:
{{"scam_probability": 0.0, "reason_code": "SAFE", "confidence": 0.9, \
"flagged_message_count": 0}}

scam_probability: 0.0 (all safe) to 1.0 (clear fraud attempt targeting this user)
reason_code: PHISHING | URGENCY | IMPERSONATION | MONEY_MULE | SOCIAL_ENGINEERING | SAFE | MIXED
flagged_message_count: integer count of suspicious messages found
"""


def _build_digest(messages: list[dict]) -> str:
    parts = []
    for i, m in enumerate(messages[:15], 1):
        content = m.get("content", "") or m.get("body", "")
        src = m.get("from_field", "unknown")
        date = m.get("msg_date", "")
        channel = "SMS" if "content" in m else "EMAIL"
        parts.append(f"[{i}] {channel} | From: {src} | Date: {date}\n{content[:500]}")
    return "\n\n".join(parts)


class CommsRiskAgent(Agent):
    name = "CommsRiskAgent"

    def run(self):
        # Load all users with their phishing prob
        users = {
            u["biotag"]: u
            for u in db.fetchall("SELECT biotag, phishing_prob FROM users")
            if u["biotag"]
        }

        # Load SMS grouped by user
        sms_by_user: dict[str, list[dict]] = defaultdict(list)
        for row in db.fetchall(
            "SELECT user_biotag, from_field, msg_date, content FROM sms_messages "
            "WHERE user_biotag != '' ORDER BY msg_date"
        ):
            sms_by_user[row["user_biotag"]].append(row)

        # Load mails grouped by user
        mail_by_user: dict[str, list[dict]] = defaultdict(list)
        for row in db.fetchall(
            "SELECT user_biotag, from_field, subject, msg_date, body FROM mail_messages "
            "WHERE user_biotag != '' ORDER BY msg_date"
        ):
            mail_by_user[row["user_biotag"]].append(row)

        all_biotags = set(sms_by_user) | set(mail_by_user)
        if not all_biotags:
            print("    No linked communications found")
            return

        scored = 0
        for biotag in all_biotags:
            messages = sms_by_user.get(biotag, []) + mail_by_user.get(biotag, [])
            if not messages:
                continue

            u = users.get(biotag, {})
            phishing_pct = int((u.get("phishing_prob", 0.5) or 0.5) * 100)
            digest = _build_digest(messages)

            prompt = _PROMPT_TEMPLATE.format(
                phishing_pct=phishing_pct,
                messages=digest,
            )

            try:
                result = llm.classify(
                    prompt,
                    model=config.MODEL_PRIMARY,
                    agent_name="CommsRiskAgent",
                )
            except Exception as e:
                print(f"    [!] LLM error for {biotag}: {e}")
                # Fallback: use phishing susceptibility alone
                result = {
                    "scam_probability": u.get("phishing_prob", 0.3) * 0.5,
                    "reason_code": "UNKNOWN",
                    "confidence": 0.3,
                }

            score = float(result.get("scam_probability", 0.0))

            # Apply user's phishing susceptibility as a multiplier
            # (a vulnerable user's risky messages are higher risk)
            phishing_weight = u.get("phishing_prob", 0.5) or 0.5
            score = min(1.0, score * (0.7 + 0.3 * phishing_weight))

            db.execute(
                "UPDATE risk_scores SET comms_score=? WHERE user_biotag=?",
                (round(score, 4), biotag),
            )
            scored += 1
            print(
                f"    {biotag}: comms_score={score:.3f} "
                f"({result.get('reason_code', '?')}) "
                f"[{len(messages)} msgs]"
            )

        print(f"    Scored communications for {scored} users")
