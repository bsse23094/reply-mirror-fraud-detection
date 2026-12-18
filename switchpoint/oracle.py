"""Independent exhaustive reference and certificate checker for small policies.

Bit j in a truth table is the Boolean result in world j. A fact has the same
value everywhere it occurs in a world, including under negation. No production
graph, action cache, support index or decision routine is consulted.
"""
from functools import lru_cache
from hashlib import sha256
import json


MAX_FACTS = 10
_FIELDS = {"id", "policy", "revision", "action", "facts", "support", "cut", "pivotal"}


def names(expr):
    """Collect syntactic dependencies, including logically redundant inputs."""
    if type(expr) is str:
        return {expr}
    if type(expr) is bool:
        return set()
    if not isinstance(expr, (list, tuple)) or len(expr) < 2:
        raise ValueError("expected a fact, Boolean or nonempty operation")
    op = expr[0]
    if op not in ("and", "or", "not") or (op == "not" and len(expr) != 2):
        raise ValueError("invalid Boolean operation")
    result = set()
    for child in expr[1:]:
        result.update(names(child))
    return result


@lru_cache(maxsize=MAX_FACTS + 1)
def _layout(n):
    """Constants determined solely by table width, shared by all policies."""
    if n > MAX_FACTS:
        raise ValueError(f"oracle supports at most {MAX_FACTS} facts per decision")
    universe = (1 << (1 << n)) - 1
    columns = tuple(sum(1 << j for j in range(1 << n) if j & (1 << i))
                    for i in range(n))
    return universe, columns


def _table(expr, vectors, universe):
    if type(expr) is str:
        return vectors[expr]
    if type(expr) is bool:
        return universe if expr else 0
    op = expr[0]
    if op == "not":
        return universe ^ _table(expr[1], vectors, universe)
    if op == "and":
        result = universe
        for child in expr[1:]:
            result &= _table(child, vectors, universe)
    else:
        result = 0
        for child in expr[1:]:
            result |= _table(child, vectors, universe)
    return result


def _action(table, all_worlds):
    if table == all_worlds:
        return "pass"
    return "fail" if table == 0 else "review"


def _replay(expr, values):
    dependencies = names(expr)
    if len(dependencies) > MAX_FACTS:
        raise ValueError("policy too wide for exhaustive reference")
    free = [x for x in dependencies if type(values.get(x)) is not bool]
    universe, columns = _layout(len(free))
    vectors = dict(zip(free, columns))
    for x in dependencies:
        if x not in vectors:
            vectors[x] = universe if values[x] else 0
    return _action(_table(expr, vectors, universe), universe)


def full(policies, values):
    """Recompute each decision from its source expression, including shared ones."""
    return {key: _replay(expr, values) for key, expr in policies.items()}


def _check_witnesses(receipt, expr, observed, free, values):
    # Low bits select free values. High bits flip observed values, so the
    # first 2**len(free) worlds are all completions of today's observations.
    order = free + observed
    universe, columns = _layout(len(order))
    vectors = {x: universe ^ col if values.get(x) is True else col
               for x, col in zip(order, columns)}
    table = _table(expr, vectors, universe)
    span = 1 << len(free)
    mask = (1 << span) - 1
    now = table & mask
    action = _action(now, mask)
    if receipt["action"] != action:
        return False

    # Pair worlds that differ in exactly one free variable.
    pivotal = [x for i, x in enumerate(free)
               if (now ^ (now >> (1 << i))) & ~columns[i] & mask]
    if receipt["pivotal"] != pivotal:
        return False
    support, cut = receipt["support"], receipt["cut"]
    if action == "review":
        return support == cut == []

    # A removal set is a cut iff it contains the changed observations of
    # some opposite world. A sufficient support intersects every such set.
    opposite = table if action == "fail" else universe ^ table
    if not opposite:
        return support == cut == []
    if any(type(s) is not list or s != sorted(set(s)) or not set(s) <= set(observed)
           for s in (support, cut)):
        return False
    support_bits = sum(1 << i for i, x in enumerate(observed) if x in support)
    cut_bits = sum(1 << i for i, x in enumerate(observed) if x in cut)

    # Collapse the free dimensions by existential quantification, then
    # close cuts upwards by adding one extra removed observation at a time.
    cuts = sum(1 << j for j in range(1 << len(observed)) if (opposite >> (j * span)) & mask)
    _, obs_columns = _layout(len(observed))
    for i, column in enumerate(obs_columns):
        cuts |= (cuts << (1 << i)) & column
    all_bits = (1 << len(observed)) - 1
    if not (cuts >> cut_bits) & 1 or (cuts >> (all_bits ^ support_bits)) & 1:
        return False
    # Accept any tied optimum. Reject even valid witnesses if smaller ones exist.
    for subset in range(all_bits + 1):
        size = subset.bit_count()
        if size < len(cut) and (cuts >> subset) & 1:
            return False
        if size < len(support) and not (cuts >> (all_bits ^ subset)) & 1:
            return False
    return True


def verify(receipt, policies, values, refs, revision, *, expected_id=None):
    """Check a JSON receipt against independently supplied trusted state.

    Proves policy consistency, exact sensitivities and witness cardinalities.
    Does not authenticate an issuer, validate event history, or prove truth of
    observations. Pass expected_id to bind a specific decision to the request.
    """
    try:
        if type(receipt) is not dict or set(receipt) != _FIELDS:
            return False
        key = receipt["id"]
        if type(key) is not str or (expected_id is not None and key != expected_id):
            return False
        if type(receipt["revision"]) is not int or receipt["revision"] != revision:
            return False
        expr = policies[key]
        digest = sha256(json.dumps(expr, separators=(",", ":")).encode()).hexdigest()
        if receipt["policy"] != digest:
            return False
        dependencies = names(expr)
        facts = receipt["facts"]
        if type(facts) is not dict or set(facts) != dependencies:
            return False
        observed, free = [], []
        for name in sorted(dependencies):
            value = values.get(name)
            detail = facts[name]
            if type(detail) is not dict or set(detail) != {"value", "refs"}:
                return False
            if type(value) is bool:
                observed.append(name)
            elif value is None or value == "conflict":
                free.append(name)
            else:
                return False
            if type(detail["value"]) is not type(value) or detail["value"] != value:
                return False
            if detail["refs"] != sorted(refs.get(name, [])):
                return False
        return _check_witnesses(receipt, expr, observed, free, values)
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        return False
