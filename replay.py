"""Frozen synthetic replay. No provider imports or external services."""
import csv
import hashlib
import io
import json
import random
import sys
from contextlib import redirect_stdout
from pathlib import Path
from time import perf_counter_ns

from agents.fusion import fuse
from agents.decision import _otsu_threshold
from legacy_replay import legacy
from triage import decide

SOURCE = Path(__file__).with_name("cases.csv")


def fixtures():
    rng = random.Random(23094)
    cases, truth, scripts = [], {}, {}
    with SOURCE.open() as f:
        for row in csv.DictReader(f):
            for i in range(4):
                key = row["family"] + "-" + str(i)
                def signal(name):
                    if row[name]:
                        return round(float(row[name]) + (rng.uniform(-.035, .035) if i else 0), 3)
                msg = row["message"] and row["message"] + " Ref " + str(1000 + len(cases))
                cases.append(dict(id=key, behavior=signal("behavior"), geo=signal("geo"),
                                  message=msg, message_id="sms/" + key if msg else None))
                truth[key] = int(row["fraud"])
                if msg:
                    scripts[msg] = row["label"]
    return cases, truth, scripts


def scripted(scripts):
    def interpret(message):
        label = scripts.get(message, "unclear")
        if label == "timeout":
            raise TimeoutError
        if label == "malformed":
            return {}
        return dict(label=label, quote=message.split(" Ref ")[0])
    return interpret


def run(cases, scripts, policy, margin=.04):
    interpret = scripted(scripts)
    calls = set()
    if policy not in ("current", "rules"):
        return [decide(c, interpret, mode=policy, margin=margin) for c in cases]

    def classify(prompt, **kwargs):
        message = prompt.split("Date: \n")[1].split("\n")[0]
        calls.add(message)
        label = interpret(message).get("label", "unclear")
        return dict(scam_probability={"routine": 0, "diversion": 1, "unclear": .5}[label])

    with redirect_stdout(io.StringIO()):
        rows = legacy(cases, classify, rules=policy == "rules")
    assert len(calls) == (0 if policy == "rules" else sum(bool(c["message"]) for c in cases))
    by_id = {r["transaction_id"]: r for r in rows}
    return [dict(id=c["id"], action="hold" if r["is_fraud"] else "release",
                 calls=int(c["message"] in calls), score=r["fusion_score"],
                 comms=r["comms_score"]) for c in cases for r in [by_id[c["id"]]]]


def metrics(rows, truth):
    misses = sum(r["action"] == "release" and truth[r["id"]] for r in rows)
    false = sum(r["action"] == "hold" and not truth[r["id"]] for r in rows)
    review = sum(r["action"] == "review" for r in rows)
    calls = sum(r["calls"] for r in rows)
    n = len(rows)
    auto = n - review
    return [misses, false, review, f"{misses + false}/{auto}", calls,
            f"{100*calls/n:.1f}%", f"{calls/n:.3f}"]


def latency(cases, scripts, policy, margin, rows):
    """Per-case compute only, with the actual cohort cutoff already available."""
    interpret = scripted(scripts)
    if policy in ("rules", "current"):
        threshold = max(.5, _otsu_threshold([r["score"] for r in rows]))

        def score(c):
            comms = 0
            if policy == "current" and c["message"]:
                try:
                    label = interpret(c["message"]).get("label")
                    comms = {"routine": 0, "diversion": .85}.get(label, .425)
                except TimeoutError:
                    comms = .2125
            value = fuse(c["behavior"], c["geo"] or 0, comms, 0)
            return "hold" if value >= threshold else "release"
    else:
        def score(c):
            return decide(c, interpret, mode=policy, margin=margin)["action"]

    times = []
    for _ in range(41):
        for case, expected in zip(cases, rows, strict=True):
            start = perf_counter_ns()
            result = score(case)
            times.append(perf_counter_ns() - start)
            assert result == expected["action"]
    times.sort()
    return "/".join(f"{times[int(q*len(times))-1]/1000:.2f}" for q in (.50, .95))


def benchmark():
    cases, truth, scripts = fixtures()
    print("Synthetic only | fixture SHA256", hashlib.sha256(SOURCE.read_text().encode()).hexdigest())
    print(len(cases), "cases,", sum(truth.values()), "fraud | estimated USD/1k at $0.001/request")
    print("policy margin FN FP review errors/auto calls rate USD p50/p95 us/case")
    automatic = {r["id"] for r in run(cases, scripts, "candidate") if r["action"] != "review"}
    matched = {}
    for policy, margin in [("rules", .04), ("current", .04), ("always", .04),
                           ("ungated", .04), ("candidate", .04),
                           ("candidate", 0), ("candidate", .08), ("candidate", .12)]:
        rows = run(cases, scripts, policy, margin)
        if margin == .04:
            matched[policy] = metrics([r for r in rows if r["id"] in automatic], truth)[3]
        print(policy, margin, *metrics(rows, truth), latency(cases, scripts, policy, margin, rows))

    print("Errors on the same candidate-auto cases:", matched)


def demo():
    cases, truth, scripts = fixtures()
    old = run(cases, scripts, "current")
    new = run(cases, scripts, "candidate")
    print("Switchpoint | synthetic replay | scripted interpretations")
    for c, a, b in zip(cases, old, new):
        if c["id"] not in ("groceries-0", "redirect-0", "silent-0", "stealth-0"):
            continue
        print("\n", c["id"], "fraud" if truth[c["id"]] else "legitimate")
        print("Observed:", c["message"] or "no linked message")
        print(f"Current {a['action']} ({a['calls']} calls, comms {a['comms']}, fusion {a['score']})"
              f" | Switchpoint {b['action']} ({b['calls']} calls)")
        print("Signals:", b["evidence"], "| Possible actions:", b["alternatives"])
        print("Route:", b["route"], "| Interpretation:", b["interpretation"])
        print("Unresolved:", b["uncertainty"], "| Next:", b["next_check"])
    print("Stealth evades both: add device enrollment history before releasing low scores.")


if __name__ == "__main__":
    if sys.argv[1:] == ["demo"]:
        demo()
    elif sys.argv[1:] == ["benchmark"]:
        benchmark()
    else:
        sys.exit("python replay.py demo|benchmark")
