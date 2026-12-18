"""Local command line. No cloud services or provider credentials."""
import argparse
import json
from pathlib import Path
import sys
import unittest

from .domains import SOURCES, outages, portfolio, readiness
from .history import History
from .oracle import verify, full


def main():
    parser = argparse.ArgumentParser(prog="python -m switchpoint")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo").add_argument("--port", type=int, default=8765)
    sub.add_parser("benchmark").add_argument("--large", action="store_true")
    sub.add_parser("test")
    sub.add_parser("release")
    sub.add_parser("outages")
    replay = sub.add_parser("replay")
    replay.add_argument("--save", type=Path)
    replay.add_argument("--receipt", type=Path)
    check = sub.add_parser("verify")
    check.add_argument("--snapshot", type=Path)
    check.add_argument("--receipt", type=Path)
    for cmd in (replay, check):
        cmd.add_argument("--id", default="D0")
    args = parser.parse_args()
    if args.command == "demo":
        from .server import serve
        serve(args.port)
    elif args.command == "benchmark":
        from . import bench, experiments
        experiments.frozen()
        experiments.acquisition()
        sys.argv = ["bench"] + (["--large"] if args.large else [])
        bench.main()
    elif args.command == "test":
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parents[1]))
        return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
    elif args.command == "release":
        h = readiness()
        for source in (None, "CI", "QA"):
            if source:
                h.withdraw(source)
            print(source or "initial", h.receipt("release"))
    elif args.command == "outages":
        h = portfolio()
        weights = {key: (i % 7)+1 for i, key in enumerate(h.policies)}
        for row in outages(h, SOURCES + ("Registry",), weights):
            print(json.dumps(row))
    else:
        if args.command == "verify" and args.snapshot:
            h = History.load(args.snapshot)
        else:
            h = portfolio()
            for source in SOURCES[:2]:
                delta = h.withdraw(source)
                if args.command == "replay":
                    print(source, len(delta["affected"]), "affected,", len(delta["changed"]),
                          "changed,", delta["visited"], "nodes evaluated")
        if args.id not in h.policies:
            parser.error("unknown decision")
        if args.command == "replay":
            if full(h.policies, h.engine.values) != h.engine.actions:
                raise RuntimeError("replay mismatch")
            if args.save:
                h.save(args.save)
            if args.receipt:
                args.receipt.write_text(json.dumps(h.receipt(args.id)), encoding="utf-8")
            print(json.dumps(h.explain(args.id), indent=2))
        else:
            cert = json.loads(args.receipt.read_text(encoding="utf-8")) if args.receipt else h.receipt(args.id)
            ok = verify(cert, h.policies, h.engine.values, h.refs(args.id), h.revision, expected_id=args.id)
            print("VERIFIED" if ok else "INVALID", args.id)
            return int(not ok)


if __name__ == "__main__":
    sys.exit(main())
