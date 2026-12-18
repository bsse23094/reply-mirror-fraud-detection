#!/usr/bin/env python3
"""
Switchpoint legacy AI Agent Challenge — Multi-Agent Fraud Detection Pipeline
======================================================================
Run:  python main.py
Output: ./output/fraud_ids.txt  (one transaction ID per line)
"""
import argparse
import os
import sys
import time

import config
import db
import langfuse_tracer as lf
from agents.ingest   import IngestAgent
from agents.behavior import BehaviorAgent
from agents.geo      import GeoAgent
from agents.comms    import CommsRiskAgent
from agents.audio    import AudioRiskAgent
from agents.fusion   import FusionAgent
from agents.decision import DecisionAgent


def _banner():
    print("=" * 60)
    print("  Switchpoint legacy — Fraud Detection Pipeline")
    print(f"  Dataset  : {config.DATASET}")
    print(f"  Data dir : {config.DATA_DIR}")
    print(f"  Session  : {config.SESSION_ID}")
    print("=" * 60)


def _run_pipeline(session_id: str):
    # Validate data directory
    if not os.path.isdir(config.DATA_DIR):
        sys.exit(
            f"[!] DATA_DIR not found: {config.DATA_DIR}\n"
            f"    Set DATASET=train or DATASET=validation in .env, "
            f"or set TRAIN_DATA_DIR / VALIDATION_DATA_DIR explicitly."
        )

    # Validate API key
    if not config.OPENROUTER_API_KEY:
        sys.exit("[!] OPENROUTER_API_KEY is not set in .env")

    # Initialize database schema
    print("\n[*] Initializing database...")
    db.init()

    pipeline = [
        IngestAgent(config.DATA_DIR),
        BehaviorAgent(),
        GeoAgent(),
        CommsRiskAgent(),
        AudioRiskAgent(),
        FusionAgent(),
        DecisionAgent(),
    ]

    total_start = time.time()
    for agent in pipeline:
        print(f"\n[*] {agent.name}")
        t0 = time.time()
        try:
            agent.run()
        except Exception as e:
            print(f"[!] {agent.name} crashed: {e}")
            import traceback
            traceback.print_exc()
        elapsed = time.time() - t0
        print(f"    Done in {elapsed:.1f}s")

    total = time.time() - total_start
    print(f"\n{'=' * 60}")
    print(f"  Pipeline complete in {total:.1f}s")
    print(f"  Output: {config.OUTPUT_FILE}")
    print(f"  Master session_id: {config.SESSION_ID}")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--triage", action="store_true", help="write Switchpoint receipts")
    parser.add_argument("--model-budget", type=int, default=None, help="enable up to N paid text requests")
    args = parser.parse_args()
    if args.triage:
        from triage_batch import run
        run(args.model_budget or 0)
        return
    if args.model_budget is not None:
        parser.error("--model-budget only applies to --triage")
    config.initialize_session_id(force_new=True)
    lf.start_session_trace(config.SESSION_ID)
    _banner()
    _run_pipeline(config.SESSION_ID)
    print(f"  Langfuse master session_id: {lf.get_master_session_id()}")
    lf.flush()


if __name__ == "__main__":
    main()
