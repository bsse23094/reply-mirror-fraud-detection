"""
DecisionAgent: Applies adaptive thresholding to produce the final fraud list.

Algorithm:
  1. Load all fusion scores.
  2. Apply Otsu's method to find the natural split between fraud / non-fraud.
  3. Guard rails:
       - At least 1 transaction flagged.
       - At most N-1 transactions flagged (never all).
       - Minimum threshold floor of 0.35 (never flag very low scores).
  4. Write flagged transaction IDs to OUTPUT_FILE, one per line.
"""
import math
import os
import csv

from agents.base import Agent


def _otsu_threshold(values: list[float]) -> float:
    if not values:
        return 0.5
    vmin, vmax = min(values), max(values)
    if vmax == vmin:
        return vmax * 0.5

    N_BINS = 200
    step   = (vmax - vmin) / N_BINS
    hist   = [0] * N_BINS
    for v in values:
        idx = min(int((v - vmin) / step), N_BINS - 1)
        hist[idx] += 1

    total  = len(values)
    sum_bg = sum(i * hist[i] for i in range(N_BINS))

    wb, mB = 0, 0.0
    best_var, best_t = -1.0, vmin + step * N_BINS // 2

    for i in range(N_BINS):
        wb += hist[i]
        wf  = total - wb
        if wb == 0 or wf == 0:
            continue
        mB += i * hist[i]
        mF  = sum_bg - mB
        mb  = mB / wb
        mf  = mF / wf
        bv  = wb * wf * (mb - mf) ** 2
        if bv > best_var:
            best_var = bv
            best_t   = vmin + (i + 0.5) * step

    return best_t


class DecisionAgent(Agent):
    name = "DecisionAgent"

    @staticmethod
    def _load_allowed_transaction_ids() -> set[str]:
        """Return transaction IDs from the currently selected dataset CSV."""
        import config
        path = os.path.join(config.DATA_DIR, "transactions.csv")
        allowed: set[str] = set()
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                tid = (row.get("transaction_id") or "").strip()
                if tid:
                    allowed.add(tid)
        return allowed

    def run(self):
        import config
        import db
        scores = db.fetchall(
            "SELECT transaction_id, fusion_score "
            "FROM risk_scores ORDER BY fusion_score DESC"
        )

        if not scores:
            print("    No risk scores — nothing to output")
            return

        values     = [float(s["fusion_score"] or 0) for s in scores]
        n          = len(values)
        threshold  = _otsu_threshold(values)

        # Apply floor and ceil guards
        threshold  = max(threshold, 0.50)
        flagged    = [s for s in scores if float(s["fusion_score"] or 0) >= threshold]

        allowed_ids = self._load_allowed_transaction_ids()
        before_valid_filter = len(flagged)
        flagged = [s for s in flagged if s["transaction_id"] in allowed_ids]
        if len(flagged) != before_valid_filter:
            print(
                f"    Filtered out {before_valid_filter - len(flagged)} IDs "
                f"not present in current dataset transactions.csv"
            )

        # Guard: must flag at least 1 and at most n-1
        if len(flagged) == 0:
            flagged = [scores[0]]  # take the single highest-scoring transaction
        if len(flagged) == n:
            # Raise threshold until at least 1 is excluded
            sorted_vals = sorted(set(values), reverse=True)
            for t in sorted_vals[1:]:
                flagged = [s for s in scores if float(s["fusion_score"] or 0) >= t]
                if len(flagged) < n:
                    threshold = t
                    break

        # Mark in DB
        all_ids    = {s["transaction_id"] for s in scores if s["transaction_id"] in allowed_ids}
        fraud_ids  = {s["transaction_id"] for s in flagged}
        legit_ids  = all_ids - fraud_ids

        db.executemany(
            "UPDATE risk_scores SET is_fraud=1 WHERE transaction_id=?",
            [(tid,) for tid in fraud_ids],
        )
        db.executemany(
            "UPDATE risk_scores SET is_fraud=0 WHERE transaction_id=?",
            [(tid,) for tid in legit_ids],
        )

        # Write output file
        os.makedirs(os.path.dirname(config.OUTPUT_FILE), exist_ok=True)
        with open(config.OUTPUT_FILE, "w", encoding="ascii") as f:
            for s in flagged:
                f.write(s["transaction_id"] + "\n")

        print(
            f"    Threshold={threshold:.4f} | "
            f"Flagged {len(flagged)}/{n} transactions as FRAUD"
        )
        print(f"    Output written to: {config.OUTPUT_FILE}")

        # Print top 10 for quick inspection
        print("\n    Top fraud transactions:")
        for s in flagged[:10]:
            print(f"      {s['transaction_id']}  score={s['fusion_score']:.4f}")
