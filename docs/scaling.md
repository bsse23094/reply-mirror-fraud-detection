# Decision propagation at portfolio scale

One local edit at a million decisions touched one node. Both sharing settings stayed below 0.025 ms for every measured sparse update. A global withdrawal changed hundreds of thousands of actions and took longer than a scan of the same compiled graph. The sparse result depends on bounded fan-out. It is not a latency guarantee for a source outage.

The main million-decision workload contained three million syntactic evidence references. A separate experiment below reaches ten million references. Neither experiment materializes a million complete histories. The high-sharing graph had 1,000,032 nonterminal nodes against 3,000,000 with independent backup facts. The lower observed build times were 8.23 and 15.50 seconds respectively. The graph fits on this machine at this width. More complex policies can consume substantially more space.

A practical next experiment would choose between scanning and incremental evaluation based on estimated fan-out. The crossover needs an equivalent scan that also identifies affected and changed decisions. Using the raw scan times as an automatic switching threshold would understate that work.

![Median local updates, global updates and compiled scans at four scales](scaling.png)

Regenerate the optional chart with `python docs/scaling_plot.py` if Matplotlib is installed. The benchmarks themselves use only Python's standard library.

## Stress test with ten facts per decision

Run `python -m switchpoint.wide` for the [separate wide-policy experiment](wide.json), seeded with 23094. Each policy requires its own local check and a conjunction of nine shared checks. Sixty-four cohorts share increasingly large suffixes. Every local check starts with a 90% probability of passing. All shared checks start true. One group-specific withdrawal occurs before the global withdrawal.

At one million decisions, the benchmark counted ten million reverse postings across 1,000,129 compiled nodes. Build time was 12.277 seconds and peak working set was 1,026 MiB. This exercises a favorable sharing pattern. Ten million unique observations would have different memory costs.

| Edit | Affected | Changed | Nodes evaluated | Time (ms) |
|---|---:|---:|---:|---:|
| Flip one local check | 1 | 1 | 1 | 0.0056 / 0.0080 / 0.0102 |
| Withdraw one cohort check | 15,625 | 14,038 | 14,039 | 36.353 |
| Withdraw global check | 1,000,000 | 886,088 | 886,217 | 1,621.242 |

Local times show p50/p95/p99 over 101 measured flips after one warmup. Each withdrawal is a single observation. The final actions matched a full independent evaluation taking 5,808.735 ms. The stress test runs a 100,000-decision pilot first, using the same memory guard as the main experiment.

## Measured results for three facts per decision

Windows with Python 3.11.9. Raw run data are in [scaling.jsonl](scaling.jsonl). All times are milliseconds unless marked otherwise.

| Decisions | Sharing | Update | p50 | p95 | p99 | Updates/s | Visited | Changed | Compiled scan | Oracle | Peak MiB |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1000 | high | sparse | 0.004 | 0.0069 | 0.007 | 240518.04 | 1 | 1 | 0.194 | 3.095 | 22 |
| 1000 | high | broad | 0.3035 | 0.4745 | 0.4775 | 3373.95 | 456 | 440 | 0.193 | 3.026 | 22 |
| 1000 | low | sparse | 0.0037 | 0.0065 | 0.0069 | 246212.12 | 1 | 1 | 0.485 | 3.060 | 23 |
| 1000 | low | broad | 0.665 | 0.8274 | 0.8394 | 1466.61 | 1664 | 664 | 0.485 | 3.076 | 23 |
| 10000 | high | sparse | 0.0039 | 0.0072 | 0.0072 | 238095.24 | 1 | 1 | 1.991 | 29.808 | 33 |
| 10000 | high | broad | 2.8047 | 3.4038 | 3.4046 | 325.74 | 4516 | 4500 | 1.999 | 29.421 | 33 |
| 10000 | low | sparse | 0.0042 | 0.0076 | 0.0078 | 215053.76 | 1 | 1 | 5.185 | 30.836 | 40 |
| 10000 | low | broad | 7.3164 | 7.8399 | 7.9626 | 135.7 | 16726 | 6726 | 5.095 | 29.972 | 40 |
| 100000 | high | sparse | 0.0058 | 0.01 | 0.0101 | 156438.03 | 1 | 1 | 27.375 | 304.762 | 140 |
| 100000 | high | broad | 53.279 | 61.7126 | 62.594 | 17.92 | 45034 | 45018 | 26.846 | 302.860 | 140 |
| 100000 | low | sparse | 0.0111 | 0.0179 | 0.0237 | 89193.83 | 1 | 1 | 88.908 | 322.044 | 226 |
| 100000 | low | broad | 131.8463 | 151.5899 | 153.7943 | 7.44 | 167355 | 67355 | 80.868 | 321.079 | 226 |
| 1000000 | high | sparse | 0.0146 | 0.0213 | 0.0213 | 64350.06 | 1 | 1 | 462.599 | 3370.529 | 1060 |
| 1000000 | high | broad | 772.8383 | 980.0736 | 980.0736 | 1.2 | 449880 | 449864 | 468.952 | 3309.755 | 1060 |
| 1000000 | low | sparse | 0.0116 | 0.0243 | 0.0243 | 75414.78 | 1 | 1 | 1126.055 | 3846.619 | 1970 |
| 1000000 | low | broad | 1696.9659 | 2014.2802 | 2014.2802 | 0.57 | 1674584 | 674584 | 1197.015 | 3617.392 | 1970 |

The history checkpoint occupied 222,565 bytes. The verifier accepted all 935 automatic receipts.

| Operation | p50 | p95 | p99 |
|---|---:|---:|---:|
| Receipt size (bytes) | 292 | 302 | 302 |
| Verify | 0.0138 | 0.0157 | 0.0271 |
| Snapshot | 0.0004 | 0.0005 | 0.0008 |
| Branch restore | 8.7499 | 8.9827 | 8.9827 |
| Load from disk | 13.2231 | 16.3641 | 16.3641 |

## What this measures

Run `python -m switchpoint.bench` from the repository root for 1,000 and 10,000 decisions. To include 100,000 and attempt 1,000,000 on Windows, use

```powershell
python -m switchpoint.bench --large | Set-Content -Encoding ascii docs/scaling.jsonl
```

Each size and sharing configuration uses two fresh Python processes, with random seeds 7 and 31. Every policy permits release exactly when a local alert is absent and either a global clearance or an alternative clearance is true. High sharing assigns 16 backup facts in round-robin order. Low sharing assigns each decision its own backup. Backups are sampled uniformly from true, false, missing and conflict. Each alert is initially true with probability 0.1. The two sharing settings draw different states, so comparisons across settings involve both graph shape and the number of surviving proofs.

- Sparse updates flip one randomly selected alert. Broad updates alternate between withdrawing the global clearance and reinstating it. The structural impact of a broad change is the full portfolio. The update clock includes collecting affected and changed IDs. It excludes generating the input, evidence ingestion, receipts, persistence and display.
- Both scenarios discard one warmup before recording 13 updates per seed, reduced to five at one million. Throughput equals total measured updates divided by total measured update time. Percentiles use pooled nearest ranks. The p99 is just the maximum with these sample counts, so use this as a scaling study, not a tail-latency guarantee.
- After each scenario, an independent truth-table evaluator recomputes every policy from the separate input dictionary. Any action mismatch aborts the run. This checks sequence endpoints, not each intermediate state. The oracle is untuned and is not the speedup denominator.
- The ablation recomputes all compiled nodes in topological order and materializes all root actions. It reuses the original compiled graph and omits the change indexes and change lists. Each endpoint is checked against this scan too. One scan warms up, then three are timed. A broad update can lose to this scan because it builds dirty sets and reports IDs. The recorded scan and oracle timings use the final state of each sequence, not the full distribution of intermediate states.
- In the JSONL rows, `nodes` excludes terminals. `affected` counts decisions referencing the edited fact. `visited` counts actual nonterminal evaluations. `changed` counts recommendations that flipped. All three work counters report medians. Build time covers Engine construction after generating input. The two-seed summaries for build and oracle use nearest-rank p50, the lower of two samples.
- Each worker measures its peak working set including Python, input, graph, update sets and reference replay. Prior to each large worker the runner projects 13 times the preceding size's peak, skipping workloads that project above 4,608 MiB or leave less than 2,048 MiB available. This is admission control, not a hard process memory limit. Background programs, Python version and CPU contention can change results. Unavailable memory telemetry suppresses large runs.

The history benchmark uses a separate 1,000-decision synthetic payee portfolio after withdrawing Atlas. It times the verifier on automatic receipts with trusted inputs already materialized. Sizes are compact JSON bytes. Snapshot creation shares the immutable batches. Branch restoration rebuilds the indexes and graph. Disk restoration also reads and checks the serialized file. Rates omit network requests and model latency. No inference provider is involved.
