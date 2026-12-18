"""Synthetic applications. All financial weights are arbitrary scenario units."""
from itertools import combinations
from random import Random

from .history import Event, History
from .planner import Planner, Check

SOURCES = ("Atlas", "Beacon", "Cedar", "Delta")


def portfolio(n=4096, seed=23094):
    rng = Random(seed)
    evidence, policies = [], {}
    for group in range(16):
        fact = f"payee/{group:02}"
        providers = [SOURCES[group // 4]]
        if group in (1, 2, 3):
            providers.append("Beacon")
        if group in (3, 7):
            providers.append("Cedar")
        for source in providers:
            origin = "Registry" if source in ("Cedar", "Delta") else source
            evidence.append(Event(f"{source}/{group}", source, fact, True,
                                  origin=origin, note="Synthetic payee ownership check"))
    for i in range(n):
        group = rng.randrange(16)
        local = f"alert/{i}"
        # An account takeover alert overrides the payee clearance.
        policies[f"D{i}"] = ("and", ("not", local), f"payee/{group:02}")
        evidence.append(Event(f"device/{i}", "Device", local, rng.random() < .075))
    return History(policies, at=1, batches=(tuple(evidence),))


def recommend(history, weights=None):
    planner = Planner(history.engine, [Check(f"payee/{g:02}", cost=3, latency=5)
                                       for g in range(16)], weights)
    answer = planner.solve(3)
    if not answer["facts"]:
        return None
    fact = answer["facts"][0]
    return dict(fact=fact, cost=answer["cost"], expected=answer["expected"],
                count=len(planner.by_fact[fact]))


def readiness():
    """Release policy with independent test runners and a blocking incident."""
    return History({"release": ("and", "signed", ("or", "ci", "audit"),
                                ("not", "incident"))}, batches=((
        Event("build", "Builder", "signed", True),
        Event("test", "CI", "ci", True, parents=("build",)),
        Event("manual", "QA", "audit", True),
        Event("status", "Ops", "incident", False)),))


def outages(h, sources, weights=None):
    """Isolated graph forks. Include derived assertions lost via prerequisite edges."""
    results = []
    lost = {}
    for size in (1, 2):
        for combo in combinations(sources, size):
            todo = [key for source in combo for key in h.sources[source]]
            removed = set()
            while todo:
                key = todo.pop()
                if key not in removed:
                    removed.add(key)
                    todo.extend(h.children.get(key, ()))
            changes = {}
            for fact in {h.events[key].fact for key in removed}:
                states = {v for k, v in h.live.get(fact, {}).items() if k not in removed}
                changes[fact] = "conflict" if len(states) > 1 else next(iter(states), None)
            branch = h.engine.fork()
            delta = branch.update(changes)
            changed = delta["changed"]
            lost[combo] = changed
            extra = changed - set().union(*(lost[(s,)] for s in combo))
            # Best single independent payee confirmation after a simulated outage.
            # Limit to newly unresolved cases, so pre-existing reviews earn no credit.
            checks = [Check(fact) for fact in changes if fact.startswith("payee/")
                      and changes[fact] is None]
            planner = Planner(branch, checks, {k: (weights or {}).get(k, 1) if k in changed
                                                else 0 for k in branch.affected(changes)})
            recovery = planner.solve(1)
            results.append(dict(sources=combo, affected=len(h.engine.affected(changes)),
                                recovery=recovery["facts"], expected_weight=recovery["expected"],
                                changed=len(changed), extra=len(extra),
                                weight=sum((weights or {}).get(k, 1) for k in sorted(changed))))
    return sorted(results, key=lambda r: -r["weight"])
