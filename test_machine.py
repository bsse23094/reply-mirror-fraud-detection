from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from switchpoint.domains import readiness, outages
from switchpoint.engine import Engine
from switchpoint.fraud import prepare, acquire
from switchpoint.history import Event, History, diff
from switchpoint.planner import Check, Planner
from switchpoint.server import Session


class HistoryTests(TestCase):
    def test_late_correction_expiration_and_recovery(self):
        h = History({"D": "a"}, at=5)
        h.append([Event("initial", "src", "a", True, start=1)])
        old = h.snapshot()
        h.append([Event("later", "src", "a", False, start=3, end=8, replaces="initial")])
        self.assertEqual(diff(h.branch(old), h), {"D": ("pass", "fail")})
        for at, action in [(0, "review"), (2, "pass"), (3, "fail"), (8, "pass")]:
            self.assertEqual(action, h.branch(at=at).engine.actions["D"])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint"
            h.save(path)
            restored = History.load(path)
            self.assertEqual(h.snapshot(), restored.snapshot())
            self.assertEqual(h.explain("D"), restored.explain("D"))
            path.write_bytes(path.read_bytes()[:-2])
            with self.assertRaises(ValueError):
                History.load(path)

    def test_priority_cascade_and_redundancy(self):
        h = readiness()
        self.assertEqual(h.withdraw("CI")["changed"], set())
        self.assertEqual(h.receipt("release")["support"], ["audit", "incident", "signed"])
        self.assertEqual(h.withdraw("QA")["changed"], {"release"})
        h.append([Event("block", "Ops", "incident", True, replaces="status")])
        self.assertEqual(h.engine.actions["release"], "fail")
        h = readiness()
        h.withdraw("Builder")
        self.assertEqual(h.refs("release")["ci"], [])
        self.assertEqual(h.engine.actions["release"], "review")

    def test_invalid_batch_is_atomic_and_replay_repeatable(self):
        h = readiness()
        old = h.snapshot()
        with self.assertRaises(ValueError):
            h.append([Event("valid", "new", "ci", False), Event("test", "CI", "ci", True)])
        self.assertEqual(h.snapshot(), old)
        self.assertNotIn("valid", h.events)
        self.assertFalse(h.append([Event("other", "new", "other", True)])["visited"])
        modified = h.branch(policies={"release": ("not", "signed")})
        self.assertTrue(diff(h, modified))
        self.assertEqual(h.branch(old).receipt("release"), readiness().receipt("release"))

    def test_immutable_rules_and_branches(self):
        expr = ["or", "x", "y"]
        h = History({"D": expr})
        expr[1] = "z"
        h.append([Event("x", "a", "x", True)])
        def scenario(i):
            twin = h.engine.fork()
            twin.update({"x": bool(i%2), "y": False})
            return twin.actions["D"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(scenario, range(50))), ["fail", "pass"]*25)
        self.assertEqual(h.engine.actions["D"], "pass")
        self.assertEqual(h.branch().engine.actions, h.engine.actions)

    def test_conflict_and_origin_failure(self):
        h = History({"D": "x"})
        h.append([Event("a","A","x",True,origin="O"),Event("b","B","x",True,origin="O")])
        rows = outages(h, ["A","B","O"], {"D": 9})
        by = {r["sources"]: r for r in rows}
        self.assertEqual(by["A","B"]["extra"], 1)
        self.assertEqual(by[("O",)]["weight"], 9)
        h.append([Event("c","C","x",False)])
        self.assertEqual(h.receipt("D")["facts"]["x"]["value"], "conflict")
        self.assertEqual(h.engine.actions["D"], "review")
        h.withdraw("O")
        self.assertEqual(h.engine.actions["D"], "fail")


class AcquisitionTests(TestCase):
    def test_exact_complements_and_costs(self):
        engine = Engine({"D": ("or", ("and", "x", ("not", "y")),
                                 ("and", ("not", "x"), "y"))}, {})
        p = Planner(engine, [Check("x", kind="human"), Check("y", kind="human")])
        self.assertEqual(p.solve(2)["expected"], 0)
        self.assertAlmostEqual(p.solve(2, exact=True)["expected"], .81)
        for limits in [dict(budget=1), dict(budget=2, latency=1),
                       dict(budget=2, capacity={"human": 1})]:
            self.assertEqual(p.solve(exact=True, **limits)["facts"], [])

    def test_stale_planner_and_invalid_capacity(self):
        engine = Engine({"D": "x"}, {})
        planner = Planner(engine, [Check("x")])
        self.assertEqual(planner.solve(1)["facts"], ["x"])
        with self.assertRaises(ValueError):
            planner.solve(float("nan"))
        engine.update({"x": True})
        with self.assertRaises(ValueError):
            planner.solve(1)

    def test_asymmetric_outcomes(self):
        p = Planner(Engine({"D": ("and", "x", "y")}, {}), [Check("x", positive=.2)])
        self.assertAlmostEqual(p.solve(1)["expected"], .72)

    def test_inference_sharing_and_dependency_invalidation(self):
        cases = [dict(id=str(i), scope="same payment", behavior=.64, geo=.16,
                      message="redirect", message_id="m") for i in range(5)]
        h, requests = prepare(cases)
        mock = Mock(return_value=dict(label="diversion", quote="redirect"))
        self.assertEqual(acquire(h, requests, mock, 0)[0], 0)
        self.assertEqual(acquire(h, requests, mock, 1)[0], 1)
        self.assertEqual(set(h.engine.actions.values()), {"fail"})
        self.assertEqual(acquire(h, requests, mock, 1)[0], 0)
        h.withdraw("Messages")
        self.assertEqual(set(h.engine.actions.values()), {"review"})
        self.assertEqual(acquire(h, requests, mock, 1)[0], 0)
        mock.assert_called_once()

    def test_demo_branches(self):
        s = Session(512)
        for source in ["Atlas", "Beacon"]:
            s.request(dict(op="withdraw", source=source))
        for i, result in enumerate(("positive", "negative", "inconclusive")):
            s.request(dict(op="rewind", index=2))
            p = s.request(dict(op="optimize"))["plan"]
            state = s.request(dict(op="investigate", fact=p["fact"], result=result))
            self.assertEqual(len(state["changed"]), p["count"] if i < 2 else 0)
            self.assertTrue(s.request(dict(op="replay"))["replay"]["equal"])
            self.assertTrue(s.request(dict(op="verify", id="D0"))["proof"]["verified"])
        s.request(dict(op="rewind", index=3))
        self.assertEqual(len(s.request(dict(op="compare", index=4))["comparison"]["changed"]), p["count"])
