import io
import json
import runpy
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from replay import fixtures, run
from triage import decide
from triage_batch import receipts, run as batch


class TestSwitchpoint(unittest.TestCase):
    case = dict(id="T1", behavior=.64, geo=.16, message="redirect T1", message_id="sms/1")

    def test_pivot(self):
        for label, expected in [("routine", "release"), ("diversion", "hold"), ("unclear", "review")]:
            model = Mock(return_value=dict(label=label, quote="redirect", confidence=1))
            result = decide(self.case, model)
            self.assertEqual(expected, result["action"])
            model.assert_called_once_with("redirect T1")

    def test_skip(self):
        model = Mock()
        for changes, expected in [({"geo": None}, "review"), ({"geo": float("nan")}, "review"),
                                  ({"message": ""}, "review"), ({"geo": .99, "behavior": .1}, "review"),
                                  ({"behavior": .1}, "release"), ({"geo": .87}, "hold")]:
            self.assertEqual(expected, decide(self.case | changes, model)["action"])
        model.assert_not_called()

    def test_fail_closed(self):
        for response, reason in [(TimeoutError(), "timeout"), (OSError(), "provider error"),
                                 ({}, "malformed output"), (None, "malformed output"),
                                 (dict(label="routine", quote="fabricated"), "unverified citation")]:
            result = decide(self.case, Mock(side_effect=[response]))
            self.assertEqual(("review", reason, 1), (result["action"], result["route"], result["calls"]))

    def test_batch_budget_and_linkage(self):
        row = dict(id="T1", user_biotag="u", behavior=.64, geo=.16, ts="2026-01-02")
        msg = dict(content="redirect T1 T2", user_biotag="u", msg_date="2026-01-01", ref="sms/1")
        model = Mock(side_effect=TimeoutError)
        rows = list(receipts([row, row | dict(id="T2")], [msg], 1, model))
        self.assertEqual(["timeout", "budget exhausted"], [r["route"] for r in rows])
        for messages in [[msg, msg], [msg | dict(msg_date="2026-01-03")],
                         [msg | dict(user_biotag="v")], [msg | dict(content="T10")]]:
            self.assertEqual("review", next(receipts([row], messages, 1, model))["action"])
        self.assertEqual(1, model.call_count)

    def test_ablation(self):
        cases, truth, scripts = fixtures()
        self.assertEqual(len(cases), len(truth))
        a, b = [run(cases, scripts, mode) for mode in ("candidate", "ungated")]
        self.assertEqual([r["action"] for r in a], [r["action"] for r in b])
        self.assertLess(sum(r["calls"] for r in a), sum(r["calls"] for r in b))
        old = run(cases, scripts, "current")
        pivot = next(i for i, c in enumerate(cases) if c["id"] == "redirect-0")
        self.assertEqual(("release", "hold"), (old[pivot]["action"], a[pivot]["action"]))

    def test_ingest_to_receipt(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            config = SimpleNamespace(DATA_DIR=directory, DATABASE_URL="", OUTPUT_FILE=str(root / "ids"))
            for name in ("mails", "locations", "sms", "users"):
                (root / (name + ".json")).write_text("[]")
            (root / "transactions.csv").write_text(
                "transaction_id,sender_id,amount,timestamp\nT1,a-b-c-d-e,25,2026-01-02T00:00:00\n")
            with patch.dict(sys.modules, config=config):
                import db
                with patch.object(db, "_DB_PATH", str(root / "test.db")):
                    batch(0)
            receipt = json.loads((root / "receipts.jsonl").read_text())
            self.assertEqual("review", receipt["action"])
            self.assertIsNone(receipt["evidence"]["geo"])
            self.assertIsNotNone(receipt["evidence"]["behavior"])

    def test_trace_payload_offline(self):
        config = SimpleNamespace(LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="", LANGFUSE_HOST="")
        http = Mock()
        with patch.dict(sys.modules, config=config, requests=http, langfuse=Mock()):
            tracer = runpy.run_path(str(Path(__file__).with_name("langfuse_tracer.py")))
            trace = tracer["start_session_trace"]("synthetic")
            tracer["log_generation"]("text", "mock", [], "{}", {}, 5)
        events = [c.kwargs["json"]["batch"][0] for c in http.post.call_args_list]
        self.assertEqual(["trace-create", "generation-create"], [e["type"] for e in events])
        self.assertEqual(trace, events[1]["body"]["traceId"])
        self.assertEqual("synthetic", events[0]["body"]["sessionId"])
