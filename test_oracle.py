"""Seeded property tests for incremental propagation, evidence and certificates."""
import copy
from hashlib import sha256
import itertools
import json
import random
import unittest

from switchpoint.engine import Engine
from switchpoint.history import Event, History
from switchpoint.oracle import full, names, verify


def expression(rng, depth):
    if not depth or rng.randrange(4) == 0:
        return rng.choice([True, False, *"abcde"])
    op = rng.choice(("and", "or", "not"))
    count = 1 if op == "not" else rng.randint(2, 4)
    return (op, *(expression(rng, depth - 1) for _ in range(count)))


def receipt_for(engine, policies, key, values):
    # Test the online witnesses without using a production history or event log.
    expr = policies[key]
    return dict(id=key, policy=sha256(json.dumps(expr, separators=(",", ":")).encode()).hexdigest(),
                facts={x: dict(value=values.get(x), refs=[]) for x in names(expr)},
                action=engine.actions[key], revision=1, **engine.analyze(key))


class DeltaProperties(unittest.TestCase):
    def test_boolean_identities_with_repeated_unknowns(self):
        policies = {"always": ("or", "x", ("not", "x")),
                    "never": ("and", "x", ("not", "x")),
                    "reduced": ("or", ("and", "x", "y"), ("and", ("not", "x"), "y"))}
        for state in (None, "conflict", True, False):
            values = {"x": state}
            engine = Engine(policies, values)
            self.assertEqual(engine.actions, {"always": "pass", "never": "fail", "reduced": "review"})
            self.assertEqual(engine.analyze("reduced")["pivotal"], ["y"])
            for key in policies:
                self.assertTrue(verify(receipt_for(engine, policies, key, values),
                                       policies, values, {}, 1))

    def test_random_updates_and_partial_overrides(self):
        for seed in (19, 418, 8221, 23094):
            rng = random.Random(seed)
            policies = {str(i): expression(rng, 4) for i in range(32)}
            engine = Engine(policies, {})
            states = (True, False, None, "conflict")
            values = {}
            for step in range(70):
                batch = {k: rng.choice(states) for k in rng.sample("abcde!", rng.randint(1, 4))}
                before = dict(engine.actions)
                delta = engine.update(batch)
                values.update(batch)
                expected = full(policies, values)
                self.assertEqual(engine.actions, expected, (seed, step))
                self.assertEqual(delta["changed"], {k for k in policies if before[k] != expected[k]})
                self.assertLessEqual(delta["changed"], delta["affected"])
                self.assertLessEqual(delta["visited"], engine.node_count)
                key = rng.choice(list(policies))
                overrides = {rng.choice("abcde"): rng.choice(states)}
                self.assertEqual(engine.possible(key, overrides),
                                 full({key: policies[key]}, values | overrides)[key])
                self.assertEqual(engine.actions, expected)
                self.assertTrue(verify(receipt_for(engine, policies, key, values),
                                       policies, values, {}, 1), (seed, step, key))
            self.assertFalse(engine.update({"irrelevant": True})["affected"])
            self.assertEqual(engine.actions, Engine(policies, values).actions)

    def test_exhaustive_joint_witnesses(self):
        policies = {"p": ("or", ("and", "a", "b"), ("and", ("not", "c"), "d"),
                          ("and", "a", "c", ("not", "d")))}
        engine = Engine(policies, {})
        for states in itertools.product((False, True, None, "conflict"), repeat=4):
            values = dict(zip("abcd", states))
            engine.update(values)
            self.assertTrue(verify(receipt_for(engine, policies, "p", values),
                                   policies, values, {}, 1), states)

    def test_random_as_of_history(self):
        policies = {"p": ("and", ("or", "a", "b"), ("not", "c")), "q": ("or", "c", "d")}
        history = History(policies, at=10)
        rng = random.Random(1099)
        assertions, events = [], []
        for i in range(70):
            start = rng.randrange(15)
            end = start + rng.randrange(1, 7)
            key = str(i)
            if assertions and rng.random() < .3:
                target = rng.choice(assertions)
                e = Event(key, "audit", replaces=target.id, start=start, end=end)
            else:
                parents = tuple(a.id for a in rng.sample(assertions, min(len(assertions), rng.randrange(3))))
                e = Event(key, "remote", rng.choice("abcd"), rng.choice((True, False)),
                          start=start, end=end, parents=parents)
                assertions.append(e)
            events.append(e)
            history.append([e])
            for at in (10, rng.randrange(16)):
                check = history if at == 10 else history.branch(at=at)
                valid = [a for a in events if a.start <= at < a.end]
                removed = {a.replaces for a in valid if a.replaces}
                live = {}
                for a in valid:
                    if a.value is not None and a.id not in removed and set(a.parents) <= live.keys():
                        live[a.id] = a
                refs = {x: sorted(k for k, a in live.items() if a.fact == x) for x in "abcd"}
                values = {}
                for x, ids in refs.items():
                    states = {live[k].value for k in ids}
                    values[x] = "conflict" if len(states) > 1 else next(iter(states), None)
                self.assertEqual(full(policies, values), check.engine.actions, (i, at))
                for key in policies:
                    self.assertTrue(verify(check.receipt(key), policies, values, refs, i + 1),
                                    (i, at, key))


class CertificateProperties(unittest.TestCase):
    def setUp(self):
        self.policies = {"case": ("or", "a", "b", ("and", "c", "d"))}
        self.history = History(self.policies)
        self.history.append([Event(x + "-1", "issuer", x, True) for x in "abc"])
        self.cert = json.loads(json.dumps(self.history.receipt("case")))
        self.values = dict.fromkeys("abc", True)
        self.refs = {x: [x + "-1"] for x in "abc"}

    def check(self, cert):
        return verify(cert, self.policies, self.values, self.refs, 1, expected_id="case")

    def test_ties_and_nonminimal_proofs(self):
        self.assertTrue(self.check(self.cert))
        for witness in (["a"], ["b"]):
            self.assertTrue(self.check(self.cert | {"support": witness}))
        for bad in ({"support": ["a", "b"]}, {"support": ["c"]}, {"support": ["b", "b"]},
                    {"cut": ["a"]}, {"cut": ["a", "b", "c"]}, {"cut": ["b", "c"]}):
            self.assertFalse(self.check(self.cert | bad), bad)

    def test_receipt_tampering(self):
        for bad in ({"revision": True}, {"revision": 2}, {"action": "review"}, {"policy": "0"},
                    {"id": "other"}, {"pivotal": ["d"]}, {"facts": {}}, {"extra": "unchecked"}):
            self.assertFalse(self.check(self.cert | bad), bad)
        for field in self.cert:
            self.assertFalse(self.check({k: v for k, v in self.cert.items() if k != field}))
        for bad in ({"refs": []}, {"refs": ["b-1"]}, {"value": 1}, {"value": False}):
            altered = copy.deepcopy(self.cert)
            altered["facts"]["a"].update(bad)
            self.assertFalse(self.check(altered), bad)
        self.history.append([Event("a-2", "second", "a", True)])
        self.assertFalse(verify(self.cert, self.policies, self.values, self.history.refs("case"), 2))
        self.assertTrue(self.check(self.cert))
