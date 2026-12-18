"""Frozen routing comparisons and reproducible portfolio acquisition experiments."""
from random import Random
from statistics import median
from time import perf_counter

from replay import fixtures, run, scripted, metrics
from .domains import portfolio, outages, SOURCES
from .engine import Engine
from .fraud import prepare, acquire
from .planner import Planner, Check


def frozen():
    cases, truth, scripts = fixtures()
    rows = {mode: run(cases, scripts, mode) for mode in ("rules", "current", "always", "candidate")}
    h, requests = prepare(cases)
    calls, audit = acquire(h, requests, scripted(scripts), len(cases))
    requested = {key for item in audit for key in item["decisions"]}
    rows["reversible"] = [dict(id=k, action={"pass": "release", "fail": "hold",
                            "review": "review"}[v], calls=int(k in requested))
                          for k, v in h.engine.actions.items()]
    assert all(a | b == a for a, b in zip(rows["candidate"], rows["reversible"], strict=True))
    assert calls == len(requested)
    # Two deliberately simple controls. Confidence is a synthetic proxy only.
    rng = Random(100)
    confidence = {c["id"]: rng.uniform(.15, .55) if scripts.get(c["message"]) in
                  ("unclear", "timeout", "malformed", None) else rng.uniform(.45, 1)
                  for c in cases}
    rows["confidence"] = [r | {"action": "review"} if confidence[r["id"]] < .4 else r
                          for r in rows["current"]]
    filtered = [c if c["behavior"] > .5 else c | {"message": ""} for c in cases]
    rows["heuristic"] = run(filtered, scripts, "current")
    auto = {r["id"] for r in rows["candidate"] if r["action"] != "review"}
    print("Synthetic | FN FP review errors/auto calls rate estimated USD/1k | same 73 cases")
    for name, result in rows.items():
        on_auto = [r for r in result if r["id"] in auto]
        print(name, *metrics(result, truth), "|", metrics(on_auto, truth)[3])
    print("Matched review count (47), rank binary predictions before scoring")
    for name in ("current", "rules", "heuristic", "confidence"):
        def rank(r):
            if name == "confidence":
                return confidence[r["id"]]
            return abs(r["score"] - .5)
        ranked = sorted(rows[name], key=rank)
        if name == "confidence":
            ranked = sorted(rows["current"], key=rank)
        print(name, metrics(ranked[47:], truth)[3])


def acquisition():
    # A case pays individually even if another case asks the identical question.
    h = portfolio()
    h.withdraw("Atlas")
    h.withdraw("Beacon")
    checks = [Check(f"payee/{i:02}", cost=3) for i in range(16)]
    planner = Planner(h.engine, checks)
    print("Independent requests", len(planner.relevant), "unique", len(planner.by_fact))
    print("3 credits: independent expected 0.9 | global", planner.solve(3))
    print("Atlas + Beacon", next(r for r in outages(portfolio(), SOURCES)
                                   if r["sources"] == ("Atlas", "Beacon")))
    ratios = []
    for seed in (11, 41, 97, *range(200, 220)):
        rng = Random(seed)
        facts = list("abcdefgh")
        checks = [Check(f, rng.randint(1, 4), rng.randint(1, 3), rng.uniform(.5, 1),
                        rng.random(), rng.choice(("human", "database"))) for f in facts]
        policies = {str(i): (rng.choice(("and", "or")), *rng.sample(facts, rng.randint(1, 3)))
                    for i in range(120)}
        planner = Planner(Engine(policies, {}), checks,
                          {k: rng.randint(1, 10) for k in policies})
        answers = []
        for mode in ("cost", "balanced", "exact"):
            timings = []
            for _ in range(6 if seed < 200 else 2):
                planner.memo.clear()
                start = perf_counter()
                plan = planner.solve(7, capacity={"human": 2}, latency=6, exact=mode == "exact",
                                     cost_only=mode == "cost")
                timings.append((perf_counter()-start)*1000)
            answers.append(plan["expected"])
            if seed < 200:
                print(seed, mode, plan, "median ms", round(median(timings[1:]), 3))
        ratios.append([round(v/answers[2], 4) for v in answers[:2]])
    print("[cost, best of three] / optimum", ratios[:3])
    for method, sample in zip(("cost", "best of three"), zip(*ratios[3:])):
        print("Held out 200-219", method, "median", median(sample), "min", min(sample),
              "mean", round(sum(sample)/len(sample), 4))


if __name__ == "__main__":
    frozen()
    acquisition()
