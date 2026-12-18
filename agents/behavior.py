"""
BehaviorAgent (Non-LLM): Statistical anomaly detection on transactions.

Scores (all in [0, 1]):
  1. amount_z_global   — z-score of amount vs ALL transactions
  2. amount_z_user     — z-score of amount vs user's own history
  3. amount_vs_salary  — transaction amount relative to monthly salary
  4. velocity          — transactions per hour in a ±1h window
  5. balance_drop      — pct drop in balance from running average
  6. iqr_outlier       — IQR fence flag (1.5x or 3x)

Final score = 0.6 * max(scores) + 0.4 * mean(scores), clipped to [0,1].
"""
import math
from datetime import datetime, timedelta
from collections import defaultdict

import db
from agents.base import Agent


def _std(vals: list[float]) -> float:
    if len(vals) < 2:
        return 0.0
    m = sum(vals) / len(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals))


def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


def _score_transaction(txn: dict, user_txns: list[dict],
                        global_mean: float, global_std: float,
                        monthly_salary: float) -> float:
    amount = txn["amount"]
    scores: list[float] = []

    # 1. Global z-score
    if global_std > 0:
        gz = abs(amount - global_mean) / global_std
        scores.append(_clamp(gz / 6.0))  # z=6 → score 1.0

    # 2. User z-score
    user_amounts = [t["amount"] for t in user_txns]
    if len(user_amounts) >= 3:
        um = _mean(user_amounts)
        us = _std(user_amounts)
        if us > 0:
            uz = abs(amount - um) / us
            scores.append(_clamp(uz / 4.0))  # z=4 → score 1.0

    # 3. Amount vs salary (daily budget ≈ monthly_salary / 22)
    if monthly_salary > 0:
        daily = monthly_salary / 22.0
        ratio = amount / daily
        # ratio > 5 → score 1.0; ratio 1-5 → linear
        scores.append(_clamp((ratio - 1.0) / 4.0))

    # 4. Velocity: transactions in ±1 hour window
    try:
        t0 = datetime.fromisoformat(txn["ts"])
    except (ValueError, TypeError):
        t0 = None

    if t0 is not None:
        win_start = t0 - timedelta(hours=1)
        win_end   = t0 + timedelta(hours=1)
        velocity = 0
        for other in user_txns:
            if other["id"] == txn["id"]:
                continue
            try:
                ot = datetime.fromisoformat(other["ts"])
            except (ValueError, TypeError):
                continue
            if win_start <= ot <= win_end:
                velocity += 1
        scores.append(_clamp(velocity / 5.0))  # 5+ per hour → score 1.0

    # 5. Balance drop: compare balance_after to running user average
    balances = [t["balance_after"] for t in user_txns if t["balance_after"] > 0]
    if len(balances) >= 3:
        avg_bal = _mean(balances)
        if avg_bal > 0:
            drop = (avg_bal - txn["balance_after"]) / avg_bal
            scores.append(_clamp(drop))

    # 6. IQR fence
    if len(user_amounts) >= 4:
        s = sorted(user_amounts)
        q1 = s[len(s) // 4]
        q3 = s[3 * len(s) // 4]
        iqr = q3 - q1
        if iqr > 0:
            if amount > q3 + 3 * iqr or amount < q1 - 3 * iqr:
                scores.append(1.0)
            elif amount > q3 + 1.5 * iqr or amount < q1 - 1.5 * iqr:
                scores.append(0.6)
            else:
                scores.append(0.0)

    if not scores:
        return 0.0

    return _clamp(0.6 * max(scores) + 0.4 * _mean(scores))


class BehaviorAgent(Agent):
    name = "BehaviorAgent"

    def run(self):
        # Load all user-sent transactions (sender has a biotag)
        all_txns = db.fetchall(
            "SELECT t.id, t.sender_id, t.amount, t.balance_after, t.ts, "
            "       u.salary "
            "FROM transactions t "
            "LEFT JOIN users u ON u.biotag = t.sender_id "
            "WHERE t.sender_id LIKE '%-%-%-%-_%' OR t.sender_id LIKE '%-%-%-_%' "
            "ORDER BY t.sender_id, t.ts"
        )

        if not all_txns:
            print("    No user transactions found")
            return

        # Global stats
        amounts = [t["amount"] for t in all_txns]
        g_mean  = _mean(amounts)
        g_std   = _std(amounts)

        # Group by user
        by_user: dict[str, list[dict]] = defaultdict(list)
        for t in all_txns:
            by_user[t["sender_id"]].append(t)

        updates = []
        for txn in all_txns:
            user_txns = by_user[txn["sender_id"]]
            salary    = float(txn.get("salary") or 0)
            # salary is annual; convert to monthly
            monthly   = salary / 12.0 if salary > 0 else 0.0
            score = _score_transaction(txn, user_txns, g_mean, g_std, monthly)
            updates.append((round(score, 4), txn["id"]))

        db.executemany(
            "UPDATE risk_scores SET behavior_score=? WHERE transaction_id=?",
            updates,
        )
        print(f"    Scored {len(updates)} transactions")
        return {key for _, key in updates}
