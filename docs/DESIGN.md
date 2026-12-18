# Reversible decisions

## Executable example

Run this from the repository root in Python.

```python
from switchpoint.history import History, Event, diff
from switchpoint.oracle import verify

h = History({"D": ("and", "signed", ("or", "bank", "audit"))}, at=10)
h.append([Event("s1", "Signer", "signed", True),
          Event("b1", "Bank", "bank", True, parents=("s1",)),
          Event("a1", "QA", "audit", True)])
then = h.snapshot()
assert h.withdraw("Bank", start=7)["changed"] == set()
assert h.receipt("D")["support"] == ["audit", "signed"]
assert h.counterfactual({"audit": False}) == {"D": ("pass", "review")}
h.append([Event("a2", "QA", "audit", False, start=8, replaces="a1")])
assert diff(h.branch(then), h) == {"D": ("pass", "review")}
assert h.branch(at=6).engine.actions["D"] == "pass"
assert h.branch(h.snapshot(known=1)).engine.actions["D"] == "pass"
assert verify(h.receipt("D"), h.policies, h.engine.values, h.refs("D"),
              h.revision, expected_id="D")
```

## Time, correction and provenance

A snapshot identifies a prefix of immutable event batches plus an effective time. Revision is the logical ingestion clock, starting at 1. Observation and valid times are application-defined integers in a common unit. Valid intervals are half-open. A later observation can correct a past interval. Version IDs are unique within a history. Retrying a duplicate is rejected before mutation. Links must reference earlier assertions, including earlier ones in the batch. Forward references and cycles are rejected. Arrival out of effective-time order is valid.

An active correction suppresses its target and introduces a new assertion. An active retraction only suppresses its target. A tombstone remains effective within its own interval even if the replacement is later withdrawn. Reassert a fresh observation to restore a claim. Withdrawal expands the source or origin to all its recorded assertions at that revision. Future assertions require a new withdrawal. Derived assertions require every referenced event to be live. Parents are event-version dependencies, not predicates about consensus. A contradictory observation does not retract the other observation. Encode reliance on consensus in the policy.

The live index groups assertions by fact. Zero witnesses means missing, one polarity means observed, both polarities mean conflict. Reliability on an event records a trust assumption. Accepted testimony has equal logical standing, with no probabilistic voting. Source independence is asserted in the input. An origin identifier allows joint withdrawal even across multiple suppliers. A different identifier cannot establish actual independence.

Snapshot captures the current immutable tuple in O(1). Historical prefix slicing costs O(number of selected batches). Appending copies the outer batch tuple, O(batch count), and walks suppressed descendants and touched facts, including their live witnesses. Use batches for streams. A branch rebuilds the graph and indexes from the prefix. Policy substitution via branch(policies=...) reinterprets the chosen history using the new rules. Keep the original history for comparison. Revisions are branch-local. Pin the intended snapshot and ID for verification. A disk checkpoint stores policy, time, ordered batches and SHA-256 over the payload. A temporary file is synced and replaced. A corrupt checkpoint is rejected. This is single-writer checkpointing without an autonomous crash log or issuer signatures.

## Compiled graph

For decision i, let F_i be a Boolean expression over named inputs. The action is pass if F_i is true in all completions of the observations, fail if false throughout, review otherwise. The grammar permits bool constants, nonempty fact names, unary not, and nonempty and/or tuples. Encode a higher-priority veto as AND(NOT veto, permission). Negative evidence must be explicit. The exact model assumes a Cartesian product of free variables. Shared keys express identity. Encode additional constraints in the policy or decline to apply this model.

1. Sort fact names lexically. Replace them with local positions. Cache up to 256 compiled expression shapes. Apply Boolean operators recursively to ordered nodes, merging equal triples and eliminating tests with equal children.
2. Instantiate each reachable triple with its fact name. Intern it across the portfolio, index direct tests, child-to-parent edges, structural references and roots. Child IDs precede parents.
3. At each node store a two-bit mask of reachable terminal values. A known input selects one child. Otherwise take the bitwise union. Constants terminate the recursion. The masks are exact by induction because an ordered path tests a given fact at most once. In particular x OR NOT x is true even when x is unknown.
4. Apply an input batch before scheduling its tests. Deduplicate nodes in increasing height buckets. Propagate changed masks only to parents that can read that child under the new valuation. A parent switching its selector is itself seeded. Therefore every node that could change is visited after its relevant descendants. All omitted nodes retain the full-replay value. Return the structural dependency union separately from changed root owners.

For V reachable nodes, E graph edges, R syntactic postings and D decisions, the live graph uses O(V+E+R+D) plus the inputs and fact map. Compilation is exponential in policy width in the worst case. Width is capped at 10, syntactic depth at 64. For one update the work is proportional to touched test postings, visited nodes, inspected parent edges, changed owners and structural postings read, plus the bounded height array. Reporting a million affected IDs already costs linear time. Engine.fork shares topology and copies masks, values and actions. It is linear in their sizes. Treat exposed graph and results as read-only. One writer per engine, independent forks for parallel experiments.

## A dual use for opposite paths

For an automatic decision, define B(p) as the observed facts contradicted by a path p to the opposite terminal. Each B(p) is nonempty. Removing its observations makes p feasible because all remaining path choices agree with observed facts and there are no repeated tests. Conversely every newly feasible opposite path requires all its blockers to be removed. Therefore a smallest B(p) is a minimum invalidating withdrawal. A subset of observed facts is sufficient exactly when it intersects every B(p). The first hitting set in increasing cardinality and lexical order is a minimum sufficient justification.

The analyzer memoizes blocker families as integer bit masks per reachable node. It avoids materializing all assignments of the entire portfolio. Worst-case storage is O(V_local 2^w) and brute-force hitting set work O(4^w) for width w. A constant needs no evidence and has no cut. For reviews, restrict known tests and reduce equal cofactors again. A surviving variable has a pair of completions differing only on that variable with opposite answers. A pivotal variable need not resolve a case by itself. A cut removes facts, which can require withdrawing multiple witnesses.

## Verification boundary

The checker in oracle.py walks the original syntax with bit-parallel exhaustive worlds. Free variables use low-order bits. Higher bits flip observed inputs. Comparing adjacent paired worlds proves pivotality. Projecting opposite worlds onto observation flips and closing upwards gives all invalidating withdrawals. A support suffices iff removing its complement is safe. Checking cardinality against this table accepts equally small alternative proofs. It checks the requested ID, policy digest, revision, complete fact values and version references, action and proof fields. Explanation metadata, comments, event authenticity, model interpretation and correctness of the supplied snapshot are outside the proof. Costs scale with 2^w and expression size. No compiled nodes or cached actions are used by verify().

## Acquisition and fault analysis

For each review d and candidate set S, intersect S with its pivotal variables. Enumerate only those checks' outcomes. Each has probability r*p for true, r*(1-p) for false and 1-r for inconclusive. Here r means probability of a conclusive accepted result. Inconclusive leaves the prior uncertainty intact. A conclusive check is assumed to adjudicate conflicts. The objective is the sum of weights times probabilities of becoming automatic, counting each decision once. It prices coverage, not correctness. Replan after each result. Use one check per shared fact. Independent outcomes across distinct checks are a modeling restriction. Specify a single common fact for shared origins or use the explicit outage simulator.

The planner caches utility per decision and local subset. A marginal gain traverses only the affected review postings. One local evaluation costs up to O(3^w V_local). Exact mode enumerates feasible subsets for at most 14 relevant checks. The approximation builds three plans by marginal gain, gain per cost, and gain per normalized resource consumption. Return the highest utility feasible plan. Each greedy pass examines at most m rounds of m candidates with feasibility checks and local cache lookups. No approximation factor is promised. Budget and serial latency are sums, capacities are counts by resource kind. Rebuild the planner after mutating its engine.

Outage analysis enumerates singles and pairs, follows the event descendant index, forks valuations and compares actual action changes. Extra impact is the joint change set minus the union of single failures. The mitigation column ranks one fresh payee confirmation weighted by the newly affected cases. Pair search is quadratic in source count and copies the mutable valuation per trial. It is intended for selected sources.
