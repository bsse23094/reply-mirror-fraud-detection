# Ten-minute engineering walkthrough

**0:00-1:30** Run the [recruiter sequence](../README.md#90-seconds-at-the-controls). Ask the audience to predict the second withdrawal. Open the map and switch from Impact to Current actions. Explain why a stable hold and a release backed by another provider have different reasons for surviving.

**1:30-2:30** Open [domains.py](../switchpoint/domains.py). Each payee has one logical clearance with one or more providers. A local alert defeats clearance. Point out that 483 decisions lose support only under the joint outage. Run `python -m switchpoint outages`. Compare Registry with Cedar plus Delta. Distinguish origin failure from independent provider failures.

**2:30-4:00** Open [engine.py](../switchpoint/engine.py). Follow one expression from its sorted slots to the shared triple table. Draw a test with its true and false successors. Terminal masks 1 and 2 mean fail and pass. Mask 3 means both remain possible. Walk through update(), including the parent guard. Describe how changing two selectors in the same batch remains safe. A selector's own change schedules that node even if child propagation would have skipped it.

**4:00-5:00** Use the [time example](DESIGN.md#executable-example). Distinguish a late correction from an observation in the original knowledge prefix. Show how withdrawing one version suppresses dependent assertions. Explain why a stable decision still needs a fresh receipt.

**5:00-6:15** Inspect D27 and show [the checker](../switchpoint/oracle.py). Contrast proof generation by reduced paths with exhaustive bit-vector verification. For A OR B, with both true, a minimum support contains either one. A minimum cut contains both. Edit a saved receipt's action and run the verification command from the README. It exits with code 1. Explain why a trusted external snapshot matters.

**6:15-7:30** Show [the planner](../switchpoint/planner.py). For a review requiring X AND Y, learning X is false settles it immediately. Learning true may still leave Y unknown. Show the XOR test to explain why a single greedy ranking can miss a valuable pair. Compare exact and approximate results in [the report](EXPERIMENTS.md).

**7:30-8:30** Run `python -m switchpoint release`. CI and QA initially support the same software release. Losing CI preserves the decision. Losing both creates a review. Point to the shared compiler and the different application rules.

**8:30-10:00** Show the scaling chart and [raw measurements](scaling.jsonl). Separate graph construction, updates, full reference evaluation, checking, history restore and display. Explain why the global edit loses to scanning. Finish with the matched-review comparison. The technical result is traceable revision and shared acquisition. There is no demonstrated improvement in predictive accuracy at equal coverage.

## Interview questions

**Why not recompute everything?** For edits affecting many roots a compiled scan can win. Sparse withdrawals have much smaller reverse dependency sets. Compare to a scan that also materializes changes before picking a crossover threshold.

**Why not keep a proof per decision?** One witness may disappear while another survives. Eager alternative proofs can grow exponentially. Only the two-bit outcome is maintained eagerly. Compute the minimum proof when asked.

**Why not three-valued logic?** Straight local operators can forget shared identity. With x unknown, x OR NOT x is still always true. One ordered path sees x once.

**What do you mean by independence?** Repeated variables denote the same fact. Event provenance records shared observations and origins. Distinct check outcomes are assumed independent for planning. Identity resolution errors and undisclosed correlations are outside the model.

**Can I trust a verified receipt?** It is consistent with the supplied rules and snapshot, including minimum witness sizes. A malicious issuer controlling both can forge a consistent story. Authenticating issuers and evidence needs a separate trust system.

**Does inference ever issue a transaction?** No. The inference adapter supplies an interpretation with an exact citation. The policy determines a recommendation. Unsupported interpretations consume an attempt and leave the uncertainty visible.

**What breaks first?** Dense fan-out, adversarial variable ordering, large local acquisition subsets, many small journal batches and frequent full branch rebuilds. Profile the actual work distribution before changing the runtime.
