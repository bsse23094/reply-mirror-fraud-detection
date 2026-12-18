"""
FusionAgent: Aggregates per-agent scores into a single fusion_score.

Design:
  Two-track fusion to avoid comms signal inflating low-risk transactions:

  Track A — Transaction-level evidence:
    base = 0.60 * behavior + 0.40 * geo
    Represents hard evidence specific to this transaction.

  Track B — User-level context amplifier:
    boost = 1 + 0.4 * comms + 0.2 * audio
    Represents the risk environment the user is in.

  fusion = min(1.0, base * boost)

  Guard: if geo_score == 0 AND behavior_score < 0.60, cap fusion at 0.45
  so purely-comms-elevated transactions don't reach high scores without
  corroborating transaction-level evidence.
"""
from agents.base import Agent


def fuse(bv, gv, cv, av):
    # Transaction-level base score
    base = 0.60 * bv + 0.40 * gv

    # User-level amplifier
    boost = 1.0 + 0.40 * cv + 0.20 * av

    fusion = min(1.0, base * boost)

    # Guard: weak transaction-level evidence → cap fusion
    # bv must be >= 0.70 OR geo must fire for a transaction to score > 0.45
    # This prevents moderate-behavior + high-comms from auto-flagging
    if gv < 0.30 and bv < 0.70:
        fusion = min(fusion, 0.45)

    return round(fusion, 4)


class FusionAgent(Agent):
    name = "FusionAgent"

    def run(self):
        import db
        scores = db.fetchall(
            "SELECT transaction_id, user_biotag, "
            "behavior_score, geo_score, comms_score, audio_score "
            "FROM risk_scores"
        )
        if not scores:
            print("    No risk scores found")
            return

        updates = []
        for s in scores:
            bv = float(s["behavior_score"] or 0)
            gv = float(s["geo_score"]      or 0)
            cv = float(s["comms_score"]    or 0)
            av = float(s["audio_score"]    or 0)

            fusion = fuse(bv, gv, cv, av)
            updates.append((fusion, s["transaction_id"]))

        db.executemany(
            "UPDATE risk_scores SET fusion_score=? WHERE transaction_id=?",
            updates,
        )
        fscores = [u[0] for u in updates]
        avg  = sum(fscores) / len(fscores) if fscores else 0
        peak = max(fscores) if fscores else 0
        print(
            f"    Fusion complete: {len(updates)} transactions, "
            f"avg={avg:.3f}, peak={peak:.3f}"
        )
