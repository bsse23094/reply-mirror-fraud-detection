"""Offline scaling tests. Each graph runs in a fresh process for peak RSS."""
import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import platform
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from .engine import Engine, ACTION
from .history import History
from .domains import portfolio
from .oracle import full, verify

MIB = 1 << 20


def memory():
    """System available MiB and peak process working set in MiB."""
    if os.name == "nt":
        # MEMORYSTATUSEX, PROCESS_MEMORY_COUNTERS (SIZE_T fields after two DWORDs).
        status = (ctypes.c_uint64 * 8)()
        status[0] = ctypes.sizeof(status)
        counters = (ctypes.c_size_t * (8 + 8 // ctypes.sizeof(ctypes.c_size_t)))()
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise ctypes.WinError()
        if not ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(counters), ctypes.sizeof(counters)
        ):
            raise ctypes.WinError()
        return status[2] // MIB, counters[8 // ctypes.sizeof(ctypes.c_size_t)] // MIB
    import resource
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        rss //= 1024
    available = 0
    if Path("/proc/meminfo").exists():
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                available = int(line.split()[1]) // 1024
    return available, rss // 1024


def timed(fn, *args):
    t = perf_counter_ns()
    result = fn(*args)
    return (perf_counter_ns() - t) / 1e6, result


def percentiles(samples):
    ordered = sorted(samples)
    return [round(ordered[math.ceil(p*len(ordered))-1], 6) for p in (.50, .95, .99)]


def workload(n, sharing, seed):
    rng = Random(seed)
    groups = 16 if sharing == "high" else n
    # Equivalent boolean shapes, different numbers of independent fallback facts.
    backup = [f"z{i}" for i in range(groups)]
    values = {"clear": True}
    for key in backup:
        values[key] = rng.choice([True, None, "conflict", False])
    policies = {}
    for i in range(n):
        key = f"a{i}"
        values[key] = rng.random() < .1
        policies[f"D{i}"] = ("and", ("not", key), ("or", "clear", backup[i % groups]))
    return policies, values


def scan(engine):
    """Ablation. Recompute the same ordered nodes, bypassing the dirty index."""
    for node in range(2, len(engine._nodes)):
        engine._masks[node] = engine._evaluate(node)
    return {key: ACTION[engine._masks[root]] for key, root in engine._roots.items()}


def measure(n, sharing, seed):
    policies, values = workload(n, sharing, seed)
    build, engine = timed(Engine, policies, values)
    runs = 5 if n >= 1_000_000 else 13
    rng = Random(seed)
    report = dict(nodes=engine.node_count, build_ms=build)
    for kind in ("sparse", "broad"):
        results = []
        for turn in range(runs+1):
            fact = f"a{rng.randrange(n)}" if kind == "sparse" else "clear"
            value = not values[fact] if kind == "sparse" else (None if values[fact] else True)
            values[fact] = value
            elapsed, delta = timed(engine.update, {fact: value})
            if turn:
                results.append([elapsed, len(delta["affected"]), len(delta["changed"]),
                                delta["visited"]])
            del delta
        # One reference replay per sequence. Scan last so it cannot mask update bugs.
        oracle_ms, expected = timed(full, policies, values)
        if engine.actions != expected:
            raise AssertionError(f"incremental mismatch {kind} {seed}")
        del expected
        scans = []
        for turn in range(4):
            elapsed, expected = timed(scan, engine)
            if engine.actions != expected:
                raise AssertionError(f"scan mismatch {kind} {seed}")
            if turn:
                scans.append(elapsed)
            del expected
        report[kind] = dict(samples=results, oracle_ms=oracle_ms, scans=scans)
    report["peak_mib"] = memory()[1]
    return report


def history_times():
    h = portfolio(1000)
    h.withdraw("Atlas")
    snap = h.snapshot()
    payloads = []
    for i in range(1000):
        key = f"D{i}"
        receipt = h.receipt(key)
        if receipt["action"] != "review":
            payloads.append((receipt, h.policies, h.engine.values, h.refs(key), h.revision))
    sizes, checks = [], []
    for args in payloads:
        sizes.append(len(json.dumps(args[0], separators=(",", ":")).encode()))
        elapsed, ok = timed(verify, *args)
        if not ok:
            raise AssertionError("invalid proof")
        checks.append(elapsed)
    snapshots = [timed(h.snapshot)[0] for _ in range(101)]
    restores, loads = [], []
    with TemporaryDirectory() as directory:
        path = Path(directory) / "events.jsonl"
        h.save(path)
        storage = path.stat().st_size
        for _ in range(8):
            ms, restored = timed(h.branch, snap)
            restores.append(ms)
            disk, loaded = timed(History.load, path)
            loads.append(disk)
            if not (loaded.engine.actions == restored.engine.actions == h.engine.actions):
                raise AssertionError("wrong actions after restore")
    return dict(storage=storage, checks=len(checks), verify_ms=percentiles(checks[1:]),
                bytes=percentiles(sizes), snapshot_ms=percentiles(snapshots[1:]),
                restore_ms=percentiles(restores[1:]), disk_ms=percentiles(loads[1:]))


def summarize(n, sharing, rows):
    for kind in ("sparse", "broad"):
        samples = [s for row in rows for s in row[kind]["samples"]]
        elapsed, affected, changed, visited = zip(*samples)
        yield dict(n=n, sharing=sharing, kind=kind, nodes=rows[0]["nodes"],
                   peak_mib=max(r["peak_mib"] for r in rows),
                   build_ms=percentiles([r["build_ms"] for r in rows])[0],
                   updates_per_s=round(1000*len(samples)/sum(elapsed), 2),
                   update_ms=percentiles(elapsed), affected=percentiles(affected)[0],
                   changed=percentiles(changed)[0], visited=percentiles(visited)[0],
                   scan_ms=percentiles([s for r in rows for s in r[kind]["scans"]])[0],
                   full_ms=percentiles([r[kind]["oracle_ms"] for r in rows])[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--large", action="store_true", help="also try 100k and 1M")
    parser.add_argument("--worker", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        n, sharing, seed = args.worker
        print(json.dumps(measure(int(n), sharing, int(seed))))
        return
    print(json.dumps(dict(python=platform.python_version(), system=platform.platform(),
                          history=history_times())), flush=True)
    projected = {}
    for n in ([1000, 10000, 100000, 1000000] if args.large else [1000, 10000]):
        for sharing in ("high", "low"):
            rows = []
            for seed in (7, 31):
                free = memory()[0]
                needed = projected.get(sharing, 64)
                if n >= 100000 and (needed > 4608 or needed > free-2048):
                    print(json.dumps(dict(skipped=n, sharing=sharing, free_mib=free,
                                          projected_mib=needed)), flush=True)
                    break
                raw = subprocess.check_output([sys.executable, "-m", "switchpoint.bench",
                                               "--worker", str(n), sharing, str(seed)])
                rows.append(json.loads(raw))
            if len(rows) == 2:
                projected[sharing] = max(r["peak_mib"] for r in rows)*13
                for row in summarize(n, sharing, rows):
                    print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
