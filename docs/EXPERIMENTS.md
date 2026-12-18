# Evaluation notes

Run `python -m switchpoint.experiments` to reproduce these comparisons, and `python replay.py benchmark` for the frozen margin sweep and ungated ablation. The [scaling report](scaling.md) covers computation separately.

## Decisions

The root README records all 120 outcomes in aggregate. The first 30 hand-authored rows generate four related variants each with seed 23094. Use [the fixture](../cases.csv) and [the preserved protocol](BASELINE.md). No cases were used to fit a threshold. Only 30 families are distinct. Model labels, failures and truth were supplied together by the fixture author. Results are implementation checks with correlated examples and no claim of external validity.

The heuristic sends a message to the legacy classifier only when behavior exceeds 0.5, then recomputes the cohort threshold. Confidence abstention uses simulated numbers seeded with 100, uniform 0.15-0.55 for missing, unclear or failed interpretations and 0.45-1 otherwise. Abstain below 0.4. This control does not measure an actual provider's calibration. The reversible adapter uses two threshold predicates gated by a diversion variable. Each predicate inside the review band remains unknown. When both are unknown, use one unresolved predicate without a model question. Malformed or ungrounded output leaves the decision open. Quotes check substring presence only.

At the same 47-review budget, leave out the 47 binary decisions closest to 0.5, breaking ties by fixture order. For simulated confidence leave out the 47 lowest confidence values. Selection does not consult the truth labels.

| Selection | Errors on 73 automatic cases |
|---|---:|
| Legacy distance | 24 |
| Rules distance | 27 |
| Behavior cutoff distance | 24 |
| Simulated confidence | 35 |
| Switchpoint v1 and reversible | 24 |

The selected IDs vary. On the identical 73 IDs chosen by Switchpoint, legacy produces 28 errors and both Switchpoint versions produce 24. On the full set, 22 of the legacy errors are in the deferred group. No reviewer outcomes were assumed. At an illustrative USD 0.001 per request, 52 logical calls per 120 cases cost USD 0.433 per thousand versus USD 0.767 for 92. Actual paid requests were zero.

The fixture has no repeated message contexts. Its call count cannot demonstrate reuse. A separate integration test gives five decisions the same message version, text, scope, question and model. One call supplies all five. A second run uses zero. Withdrawing the parent message invalidates all five and suppresses further calls. Default scope is the decision ID. Sharing needs an explicit common scope. Inference is injected into acquire() and provider timeouts or invalid answers consume the attempt. No provider is needed to run the project.

## Portfolio

The synthetic demo draws 4,096 payments across 16 payees, with independent device alerts. Atlas and Beacon overlap. Cedar and Delta rely on Registry. An Atlas plus Beacon outage changes 1,442 actions. Of these, 483 survive either outage individually. Registry alone changes 1,864 actions, exactly the Cedar and Delta joint set. A per-decision strategy would ask 1,442 questions against six distinct payee facts. At three synthetic credits per check, a single independent request has expected yield 0.9. One shared request has expected yield 235.8. Both signs settle the payee condition, 10% of attempts settle nothing. These results depend on perfect identity linkage within each payee. They cannot be interpreted as financial savings.

## Acquisition quality

Each seed generates 120 weighted expressions over eight facts with one to three variables each. Monetary budget 7, serial latency 6 and at most two human checks. Costs, outcomes and reliability are synthetic. Expected utility is computed analytically. The exact solver enumerates all feasible subsets. Timing excludes generation and index construction. Five repetitions follow one warmup on the development seeds.

| Seed | Cost greedy | Best of three | Optimum | Best of three median ms | Exact median ms |
|---|---:|---:|---:|---:|---:|
| 11 | 292.98 | 292.98 | 292.98 | 7.71 | 9.83 |
| 41 | 198.85 | 224.45 | 224.45 | 6.27 | 10.82 |
| 97 | 127.45 | 250.81 | 250.81 | 8.66 | 12.84 |

The first heuristic spent all the latency budget on two cheap checks for seed 97. That observation prompted the additional rankings. On 20 subsequent seeds 200-219, mean achieved utility divided by optimum rose from 92.14% to 99.16%, minimum from 57.40% to 92.69%. Ratios are rounded to four decimals per seed. These small workloads favor exact search when quality matters. For XOR over two unknowns every singleton has zero value. All three greedy runs stop immediately, whereas the pair resolves with probability 0.81 at 90% conclusive probability each. This is a regression test for a known failure.
