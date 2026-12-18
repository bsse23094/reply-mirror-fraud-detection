# Switchpoint | Decision Time Machine

What happens when yesterday's trusted evidence turns out to be wrong?

Withdraw one provider from 4,096 synthetic payment decisions. Switchpoint finds the decisions that depended on it, preserves conclusions with other support, and tells you which check would resolve the most open reviews. Rewind and try the opposite answer.

## Start locally

From the repository root on Windows with Python 3.11, run

```powershell
python -m switchpoint demo
```

Open [127.0.0.1:8765](http://127.0.0.1:8765/). Stop with Ctrl+C. Use `--port 8766` for another instance. The demo, tests and experiments use the standard library. All data and investigation outcomes are synthetic. The server keeps one shared timeline in memory per process. Reset or restart clears it. Nothing here executes a payment.

## 90 seconds at the controls

1. **0-15 s** Select Atlas to trace its dependencies, then withdraw it. Of 1,040 linked decisions, 236 change. Use the decision shortcuts to inspect a new review or a release with backup evidence. Show the map to see the entire portfolio.
2. **15-30 s** Withdraw Beacon. Another 1,206 actions change. Some depended on either provider remaining available. Run full recomputation to check the entire current action map.
3. **30-50 s** Choose **Find shared evidence**. Six unresolved payee facts account for 1,442 reviews. The best single check covers 262 of them. Its expected yield is 235.8 with a 10% chance of no answer.
4. **50-65 s** Simulate **Confirmed**. Inspect D27 and verify its receipt. The new evidence resolves 262 reviews and the graph evaluates 263 of 4,112 nodes.
5. **65-90 s** Rewind to R2, find shared evidence again, and choose **Rejected**. Compare R4 with R3. The same 262 cases now go to hold. Try **Inconclusive** on another branch. It resolves none.

## How it works

```mermaid
flowchart LR
  E[Immutable evidence batches] --> V[Active assertions by fact]
  V --> B[Shared ordered Boolean graph]
  B --> A[Pass / fail / review]
  B --> P[Minimum supports and cuts]
  B --> U[Pivotal unknowns]
  U --> I[Portfolio investigations]
  I -->|new evidence| E
  P --> C[Independent truth-table checker]
  V --> C
  R[Policy expressions] --> B
  R --> C
```

A node stores two bits indicating whether false and true remain possible. An update propagates only when those possibilities change. A receipt is reconstructed from current evidence even if the action stayed the same. One set of paths to the opposite outcome answers two questions. Which observations suffice to justify this decision? Which smallest withdrawal would invalidate it?

Read the [algorithm and API](docs/DESIGN.md), [research and alternatives](docs/RESEARCH.md), [architecture decisions](docs/ADR.md), [walkthrough and interview guide](docs/WALKTHROUGH.md) and [engineering log](docs/PROGRESS.md).

## Reproduce the results

```powershell
python -m switchpoint test
python -m switchpoint replay --id D27 --save output/state.sp --receipt output/D27.json
python -m switchpoint verify --id D27 --snapshot output/state.sp --receipt output/D27.json
python -m switchpoint outages
python -m switchpoint release
python replay.py demo
python replay.py benchmark
python -m switchpoint benchmark
python -m switchpoint benchmark --large
python -m switchpoint.wide
```

The default benchmark runs routing, acquisition and 1k/10k graph experiments. The last two commands separately exercise larger portfolios in memory-checked subprocesses. Run them sequentially. The optional chart regeneration script needs Matplotlib.

### Frozen fraud cases

| Policy | Misses | False holds | Review | Errors / automatic | Logical calls |
|---|---:|---:|---:|---:|---:|
| Rules | 40 | 12 | 0 | 52/120 | 0 |
| Reply Mirror | 31 | 19 | 0 | 50/120 | 92 |
| Always request | 15 | 9 | 47 | 24/73 | 120 |
| Behavior cutoff | 36 | 14 | 0 | 50/120 | 43 |
| Simulated confidence | 26 | 15 | 32 | 41/88 | 92 |
| Switchpoint v1 | 15 | 9 | 47 | 24/73 | 52 |
| Reversible adapter | 15 | 9 | 47 | 24/73 | 52 |

The reversible adapter preserves v1 actions on this frozen workload. With 47 reviews allocated by distance from 0.5, Reply Mirror also makes 24 errors on its 73 automatic decisions. These scripted cases do not demonstrate better production accuracy. See [controls, matched comparisons and acquisition results](docs/EXPERIMENTS.md).

### Measured scaling

On Windows, one million decisions with ten million structural references used 1,026 MiB peak working set in a high-sharing run. One local edit took 0.0056 ms median. A single cohort edit took 36.35 ms and a global edit took 1.62 s. These measurements concern the compiled engine. They exclude journal persistence, UI work and model latency. A separate test verified 935 small automatic receipts at 0.0138 ms median. Widespread changes can be slower than a compiled scan.

![Measured update and scan times on synthetic portfolios](docs/scaling.png)

See the [scaling report](docs/scaling.md), [raw rows](docs/scaling.jsonl) and [ten-reference stress run](docs/wide.json).

## Scope

Policies have at most ten distinct Boolean facts per decision. Missing or conflicting inputs admit both values. The engine abstains when both outcomes remain possible. Its counterfactuals describe policy behavior under substitutions. It has no causal model. The verifier requires trusted external state. The acquisition planner assumes explicit outcome probabilities and independent check results. It cannot estimate real losses prevented.

The original challenge pipeline at `8c44526` and Switchpoint v1 at `253f5cc` remain available. Their [commands and data model](docs/BASELINE.md) are separate from the local time machine. Legacy `main.py` uses external services and can incur charges. The new commands run offline.
