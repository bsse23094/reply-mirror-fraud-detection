"""Reversible Boolean policy engine. Terminals 0/1 mean false/true.

Ordered paths test each variable at most once. Thus for an unknown test the
union of reachable child terminals is exact, even with repeated input facts.
Only these two bits per node participate in incremental value propagation.
Proofs are reconstructed on demand from current facts, never cached by action.
"""
from collections import defaultdict
from copy import copy
from functools import cache, lru_cache
from itertools import combinations

WIDTH = 10
ACTION = {1: "fail", 2: "pass", 3: "review"}


def _validate(values):
    for key, value in values.items():
        if not isinstance(key, str) or not key:
            raise ValueError("expected nonempty fact name")
        if type(value) is not bool and value is not None and value != "conflict":
            raise ValueError(f"invalid value for {key}")


def _inputs(expr, names, depth=0):
    # Bounded syntax depth also rejects cycles in Python lists.
    if depth > 64:
        raise ValueError("cyclic or too deep expression")
    if isinstance(expr, str) and expr:
        names.add(expr)
    elif type(expr) is bool:
        return
    elif (isinstance(expr, (tuple, list)) and len(expr) >= 2
          and (expr[0] in ("and", "or") or (expr[0] == "not" and len(expr) == 2))):
        for arg in expr[1:]:
            _inputs(arg, names, depth + 1)
    else:
        raise ValueError("invalid expression")


def _shape(expr, positions):
    if isinstance(expr, str):
        return positions[expr]
    if type(expr) is bool:
        return int(expr)
    return (expr[0], *(_shape(arg, positions) for arg in expr[1:]))


@lru_cache(maxsize=256)
def _plan(shape):
    """Compile one parameterized shape. Discard unreachable Apply intermediates."""
    nodes = [(WIDTH, 0, 0), (WIDTH, 1, 1)]
    unique = {}

    def make(slot, low, high):
        if low == high:
            return low
        triple = slot, low, high
        idx = unique.setdefault(triple, len(nodes))
        if idx == len(nodes):
            nodes.append(triple)
        return idx

    @cache
    def apply(op, a, b):
        if a < 2 and b < 2:
            if op == "not":
                return 1 - a
            return a & b if op == "and" else a | b
        x, al, ah = nodes[a]
        y, bl, bh = nodes[b]
        if x < y:
            bl = bh = b
        elif y < x:
            al = ah = a
        return make(min(x, y), apply(op, al, bl), apply(op, ah, bh))

    def build(tree):
        if type(tree) is int:
            return tree if tree < 2 else make(tree - 2, 0, 1)
        op, arg, *args = tree
        root = build(arg)
        if op == "not":
            return apply(op, root, 0)
        for other in args:
            root = apply(op, root, build(other))
        return root

    plan = []

    @cache
    def emit(idx):
        if idx < 2:
            return idx
        slot, low, high = nodes[idx]
        plan.append((slot, emit(low), emit(high)))
        return len(plan) + 1

    root = emit(build(shape))
    return root, tuple(plan)


class Engine:
    """Immutable graph, mutable valuation. Use fork() for concurrent scenarios.

    Policies and results are read-only to callers. Serialize writes to one engine.
    None and 'conflict' admit both Boolean completions but retain distinct provenance.
    """

    def __init__(self, policies, values):
        _validate(values)
        self.generation = 0
        self.values = dict(values)
        self.policies = policies
        self._nodes = [None, None]
        self._levels = bytearray([0, 0])
        self._masks = bytearray([1, 2])
        self._roots = {}
        self._references = defaultdict(list)
        self._tests = defaultdict(list)
        self._parents = defaultdict(list)
        self._owners = defaultdict(list)
        unique = {}
        for key, expr in policies.items():
            names = set()
            _inputs(expr, names)
            if len(names) > WIDTH:
                raise ValueError(f"maximum {WIDTH} facts per policy")
            inputs = sorted(names)
            for name in inputs:
                self._references[name].append(key)
            positions = {name: i for i, name in enumerate(inputs, 2)}
            root, plan = _plan(_shape(expr, positions))
            ids = [0, 1]
            for slot, left, right in plan:
                name, low, high = triple = (inputs[slot], ids[left], ids[right])
                node = unique.setdefault(triple, len(self._nodes))
                if node == len(self._nodes):
                    self._nodes.append(triple)
                    self._levels.append(1 + max(self._levels[low], self._levels[high]))
                    self._tests[name].append(node)
                    for child in (low, high):
                        if child >= 2:
                            self._parents[child].append(node)
                    self._masks.append(self._evaluate(node))
                ids.append(node)
            self._roots[key] = ids[root]
            self._owners[ids[root]].append(key)
        self.node_count = len(self._nodes) - 2
        self.actions = {key: ACTION[self._masks[root]] for key, root in self._roots.items()}

    def fork(self):
        twin = copy(self)
        twin.values = self.values.copy()
        twin.actions = self.actions.copy()
        twin._masks = self._masks.copy()
        return twin

    def dependencies(self, key):
        names = set()
        _inputs(self.policies[key], names)
        return tuple(sorted(names))

    def affected(self, facts):
        return {key for name in facts for key in self._references.get(name, ())}

    def _evaluate(self, node):
        name, low, high = self._nodes[node]
        value = self.values.get(name)
        if type(value) is bool:
            return self._masks[high if value else low]
        return self._masks[low] | self._masks[high]

    def update(self, changes):
        """Apply an atomic batch in child-before-parent rank buckets."""
        _validate(changes)
        self.generation += 1
        pending = [set() for _ in range(WIDTH + 1)]
        dirty = []
        for name, value in changes.items():
            old = self.values.get(name)
            self.values[name] = value
            if old != value:
                dirty.append(name)
                if type(old) is bool or type(value) is bool:
                    for node in self._tests.get(name, ()):
                        pending[self._levels[node]].add(node)
        changed = set()
        visited = 0
        for bucket in pending:
            visited += len(bucket)
            for node in bucket:
                mask = self._evaluate(node)
                if mask == self._masks[node]:
                    continue
                self._masks[node] = mask
                for key in self._owners.get(node, ()):
                    self.actions[key] = ACTION[mask]
                    changed.add(key)
                for parent in self._parents.get(node, ()):
                    name, low, high = self._nodes[parent]
                    value = self.values.get(name)
                    if type(value) is not bool or node == (high if value else low):
                        pending[self._levels[parent]].add(parent)
        return dict(affected=self.affected(dirty), changed=changed, visited=visited)

    def possible(self, key, overrides):
        _validate(overrides)

        @cache
        def walk(node):
            if node < 2:
                return 1 << node
            name, low, high = self._nodes[node]
            value = overrides.get(name, self.values.get(name))
            if type(value) is bool:
                return walk(high if value else low)
            return walk(low) | walk(high)

        return ACTION[walk(self._roots[key])]

    def analyze(self, key):
        root = self._roots[key]
        mask = self._masks[root]
        if mask == 3:
            # Restrict facts and reduce again. Surviving labels are exactly the
            # variables whose cofactors differ under at least one completion.
            unique = {}

            @cache
            def restrict(node):
                if node < 2:
                    return node
                name, low, high = self._nodes[node]
                value = self.values.get(name)
                if type(value) is bool:
                    return restrict(high if value else low)
                left, right = restrict(low), restrict(high)
                if left == right:
                    return left
                return unique.setdefault((name, left, right), len(unique) + 2)

            restrict(root)
            return dict(pivotal=sorted({t[0] for t in unique}), support=[], cut=[])

        # Each path to the opposite terminal is blocked by some observations.
        # Removing those blockers admits the path. Keeping a hitting set across
        # all blocker sets rules out *every* path to that opposite terminal.
        names = self.dependencies(key)
        bits = {name: 1 << i for i, name in enumerate(names)}

        @cache
        def blockers(node):
            if node < 2:
                return set() if 1 << node == mask else {0}
            name, low, high = self._nodes[node]
            value = self.values.get(name)
            a = bits[name] if value is True else 0
            b = bits[name] if value is False else 0
            return {a | cut for cut in blockers(low)} | {b | cut for cut in blockers(high)}

        cuts = blockers(root)
        if not cuts:
            return dict(pivotal=[], support=[], cut=[])
        minimum = min(cuts, key=lambda x: (x.bit_count(), [n for n in names if x & bits[n]]))
        observed = [n for n in names if type(self.values.get(n)) is bool]
        for size in range(1, len(observed) + 1):
            for support in combinations(observed, size):
                keep = sum(bits[n] for n in support)
                if all(keep & cut for cut in cuts):
                    return dict(pivotal=[], support=list(support),
                                cut=[n for n in names if minimum & bits[n]])
        raise AssertionError("automatic decision has an unblocked opposite path")
