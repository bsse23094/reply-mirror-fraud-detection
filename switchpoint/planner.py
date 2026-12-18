"""Budgeted acquisition. Utility counts newly conclusive decisions, weighted by severity."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations, product
from math import prod, isfinite

RESOURCES = ("compute", "database", "cache", "local", "remote", "external", "human")


@dataclass(frozen=True, slots=True)
class Check:
    fact: str
    cost: int = 1
    latency: int = 1
    reliability: float = .9
    positive: float = .5
    kind: str = "external"

    def __post_init__(self):
        if (self.kind not in RESOURCES or not self.fact or type(self.cost) is not int
                or self.cost < 0 or type(self.latency) is not int or self.latency < 0
                or not 0 <= self.reliability <= 1 or not 0 <= self.positive <= 1):
            raise ValueError("invalid check")

    def outcomes(self):
        return ((True, self.reliability*self.positive),
                (False, self.reliability*(1-self.positive)), (None, 1-self.reliability))


class Planner:
    """One check per fact. Freeze the engine while planning. Replan after each outcome."""
    def __init__(self, engine, checks, weights=None):
        self.engine = engine
        self._generation = engine.generation
        self.checks = {}
        for check in checks:
            if check.fact in self.checks:
                raise ValueError("duplicate acquisition")
            self.checks[check.fact] = check
        self.by_fact = defaultdict(set)
        self.relevant = {}
        self.weights = {}
        self.memo = {}
        for key in engine.affected(self.checks):
            if engine.actions[key] != "review":
                continue
            facts = frozenset(engine.analyze(key)["pivotal"]) & self.checks.keys()
            if not facts:
                continue
            self.relevant[key] = facts
            self.weights[key] = (weights or {}).get(key, 1)
            if not isfinite(self.weights[key]) or self.weights[key] < 0:
                raise ValueError("invalid exposure")
            for f in facts:
                self.by_fact[f].add(key)

    def _utility(self, key, chosen):
        local = tuple(sorted(self.relevant[key].intersection(chosen)))
        if not local:
            return 0
        pair = key, local
        if pair not in self.memo:
            expected = 0.
            for outcomes in product(*(self.checks[f].outcomes() for f in local)):
                probability = prod(p for _, p in outcomes)
                overrides = {f: v for f, (v, _) in zip(local, outcomes) if v is not None}
                if probability and self.engine.possible(key, overrides) != "review":
                    expected += probability
            self.memo[pair] = expected * self.weights[key]
        return self.memo[pair]

    def utility(self, chosen):
        if self.engine.generation != self._generation:
            raise ValueError("rebuild planner after evidence changes")
        return sum(self._utility(k, chosen) for k in sorted(self.relevant))

    def solve(self, budget, *, latency=None, capacity=None, exact=False, cost_only=False):
        if self.engine.generation != self._generation:
            raise ValueError("rebuild planner after evidence changes")
        limits = [budget, *(capacity or {}).values()]
        if latency is not None:
            limits.append(latency)
        if any(type(x) is not int or x < 0 for x in limits):
            raise ValueError("budgets must be nonnegative integers")
        candidates = sorted(self.by_fact)

        def feasible(items):
            checks = [self.checks[f] for f in items]
            used = Counter(c.kind for c in checks)
            return (sum(c.cost for c in checks) <= budget
                    and (latency is None or sum(c.latency for c in checks) <= latency)
                    and all(used[k] <= v for k, v in (capacity or {}).items()))

        selected = ()
        if exact:
            if len(candidates) > 14:
                raise ValueError("exact search limited to 14 relevant checks")
            best = 0
            for n in range(1, len(candidates)+1):
                for items in combinations(candidates, n):
                    if feasible(items):
                        value = self.utility(items)
                        if value > best + 1e-10:
                            best, selected = value, items
        else:
            def greedy(mode):
                selected = ()
                while True:
                    winner, rank = None, (0, 0)
                    for f in candidates:
                        trial = selected + (f,)
                        if f in selected or not feasible(trial):
                            continue
                        gain = sum(self._utility(k, trial) - self._utility(k, selected)
                                   for k in sorted(self.by_fact[f]))
                        c = self.checks[f]
                        price = c.cost
                        if mode == "balanced":
                            price = c.cost / max(1, budget)
                            if latency is not None:
                                price += c.latency / max(1, latency)
                            if c.kind in (capacity or {}):
                                price += 1 / max(1, capacity[c.kind])
                        elif mode == "gain":
                            price = 1
                        score = (gain / max(1e-12, price), gain)
                        if gain > 1e-10 and score > rank:
                            winner, rank = f, score
                    if winner is None:
                        break
                    selected += (winner,)
                return selected

            selected = greedy("cost")
            if not cost_only:
                selected = max((selected, greedy("balanced"), greedy("gain")), key=self.utility)
        return dict(facts=list(selected), expected=self.utility(selected),
                    cost=sum(self.checks[f].cost for f in selected),
                    latency=sum(self.checks[f].latency for f in selected))
