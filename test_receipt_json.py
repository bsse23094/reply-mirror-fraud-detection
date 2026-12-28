"""Synthetic-only regression tests for standard JSON receipt evidence."""
import io
import json
import math
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from triage import decide
from triage_batch import receipts, run as batch


class TestReceiptJson(unittest.TestCase):
    row = dict(id="T1", user_biotag="synthetic", behavior=.64, geo=.16,
               ts="2026-01-02")

    def test_nonfinite_signals_review_with_strict_json_evidence(self):
        provider = Mock()
        for field in ("behavior", "geo"):
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(field=field, value=value):
                    result = next(receipts([self.row | {field: value}], [], 1, provider))
                    self.assertEqual(("review", "incomplete signals", 0),
                                     (result["action"], result["route"], result["calls"]))
                    self.assertEqual("unverified transaction signals", result["uncertainty"])
                    self.assertEqual("Recover missing or invalid behavior/GPS observations.",
                                     result["next_check"])
                    parsed = json.loads(json.dumps(result, allow_nan=False))
                    self.assertIsNone(parsed["evidence"][field])
                    other = "geo" if field == "behavior" else "behavior"
                    self.assertEqual(self.row[other], parsed["evidence"][other])
        provider.assert_not_called()

    def test_ordinary_evidence_and_decisions_unchanged(self):
        case = self.row | dict(message="redirect T1", message_id="sms/1")
        provider = Mock(return_value=dict(label="routine", quote="redirect"))
        result = decide(case, provider)
        self.assertEqual(("release", 1), (result["action"], result["calls"]))
        self.assertEqual(dict(behavior=.64, geo=.16, message="sms/1"), result["evidence"])
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        provider.assert_called_once_with("redirect T1")

        invalid = decide(self.row | dict(behavior=-.1))
        self.assertEqual("review", invalid["action"])
        self.assertEqual(-.1, invalid["evidence"]["behavior"])
        self.assertEqual(invalid, json.loads(json.dumps(invalid, allow_nan=False)))

    def test_batch_writer_rejects_unexpected_nonfinite_payload_before_replace(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            config = SimpleNamespace(DATA_DIR=directory, DATABASE_URL="",
                                     OUTPUT_FILE=str(root / "ids"))
            for name in ("mails", "locations", "sms", "users"):
                (root / (name + ".json")).write_text("[]")
            (root / "transactions.csv").write_text(
                "transaction_id,sender_id,amount,timestamp\n"
                "T1,a-b-c-d-e,25,2026-01-02T00:00:00\n")
            target = root / "receipts.jsonl"
            previous = '{"id":"prior-synthetic"}\n'
            target.write_text(previous)
            # Simulate an unexpected non-finite value entering a future receipt field.
            # The writer must not replace a valid prior file with invalid JSONL.
            fabricated = [dict(id="T1"), dict(id="T2", evidence={"message": math.inf})]
            with patch.dict(sys.modules, config=config):
                import db
                with patch.object(db, "_DB_PATH", str(root / "test.db")), \
                     patch("triage_batch.receipts", return_value=iter(fabricated)):
                    with self.assertRaises(ValueError):
                        batch(0)
            self.assertEqual(previous, target.read_text())
