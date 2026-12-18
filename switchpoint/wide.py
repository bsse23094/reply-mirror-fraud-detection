"""Stress ten structural references per policy under heavy subgraph reuse."""
import json
from random import Random
import subprocess
import sys

from .bench import memory, timed, percentiles
from .engine import Engine
from .oracle import full


def measure(n):
    rng = Random(23094)
    # 64 overlapping cohorts. Each has 8 shared checks and a global final gate.
    suffixes = [("and", *(f"s{j}/{group >> j}" for j in range(8)), "z")
                for group in range(64)]
    policies = {}
    values = {fact: True for expr in suffixes for fact in expr[1:]}
    for i in range(n):
        key = f"a{i}"
        policies[f"D{i}"] = ("and", key, suffixes[i % 64])
        values[key] = rng.random() > .1
    build_ms, engine = timed(Engine, policies, values)
    references = sum(map(len, engine._references.values()))
    if references != n * 10:
        raise AssertionError("missing reference postings")
    results = {}
    for kind, keys in (("local", [f"a{rng.randrange(n)}" for _ in range(102)]),
                       ("group", ["s0/0"]), ("global", ["z"])):
        times = []
        for key in keys:
            values[key] = not values[key] if kind == "local" else None
            ms, delta = timed(engine.update, {key: values[key]})
            times.append(ms)
            if kind == "local" and (len(delta["changed"]) != 1 or delta["visited"] != 1):
                raise AssertionError("unexpected sparse work")
        sample = times[1:] if kind == "local" else times
        results[kind] = dict(samples=len(sample), ms=percentiles(sample) if len(sample)>1 else sample,
                             affected=len(delta["affected"]), changed=len(delta["changed"]),
                             visited=delta["visited"])
        del delta
    elapsed, expected = timed(full, policies, values)
    if expected != engine.actions:
        raise AssertionError("full replay mismatch")
    return dict(n=n, seed=23094, references=references, nodes=engine.node_count,
                build_ms=build_ms, updates=results, oracle_ms=elapsed,
                endpoint_equal=True, peak_mib=memory()[1])


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        print(json.dumps(measure(int(sys.argv[2]))))
        return
    rows = []
    needed = 512
    for size in (100_000, 1_000_000):
        available = memory()[0]
        if needed > min(4608, available - 2048):
            rows.append(dict(skipped=size, projected_mib=needed, available_mib=available))
            break
        output = subprocess.check_output([sys.executable, "-m", "switchpoint.wide",
                                          "--worker", str(size)])
        row = json.loads(output)
        rows.append(row)
        needed = 13 * row["peak_mib"]
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
