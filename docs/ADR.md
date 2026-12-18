# Architecture decisions

## 001 | Keep the challenge pipeline as a control

The starting implementation runs seven sequential Python agents over SQLite or PostgreSQL. No LangGraph conditional routing exists in this checkout. The text agent spends a call per linked user digest on a cold cache, then assigns that score across the user's transactions. Audio is independent. Original thresholding can force a fraud label even in a clean batch. Langfuse observes model generations, not the justification of each decision. The v1 adapter already asks a narrower question but discards the dependency graph after returning each receipt. The new path begins at structured evidence. It leaves both previous entry points untouched. The synthetic comparison bypasses audio and raw ingest and cannot characterize those stages.

## 002 | Bound the language and compile exact completions

See [four alternatives](RESEARCH.md). Unbounded inference would require a solver or potentially explosive proof sets. Ten distinct variables per expression and depth 64 permit exact witness checks and a small independent verifier. Interned ordered Boolean nodes share repeated suffixes. Python dictionaries, integer node IDs, byte masks, reverse lists and per-height dirty sets fit the measured workload. Lexical ordering is deterministic but can be poor. Persist source expressions for reconstruction. Raw node IDs have no cross-version meaning.

## 003 | Keep provenance separate from truth

With two bank verifications, retracting one changes a receipt without changing the Boolean value. Store evidence IDs under the fact and derive proofs on demand. Cache the possible terminal set only. Revocation follows version links. Explicit unknowns prevent failure from becoming a negative observation. Refuse cyclic definitions. A future rules language with recursive policies would need separate fixed-point semantics.

## 004 | Pay for resolving decisions

A cheap shared acquisition may dominate many expensive local checks. Optimize expected weight leaving review, with a dedicated small exact solver and three marginal rankings for larger portfolios. This objective ignores the cost of a wrong automatic conclusion. It is suitable for testing routing under declared assumptions. Financial deployment would require empirical outcome models, error costs and review-quality estimates.

## 005 | Favor auditable replay and local execution

The single-writer journal shares immutable batches across snapshots. Rebuilding a branch is slower than copying graph masks alone but provides fresh indexes. A standalone oracle uses the expression tree and no engine nodes. In the demo, Canvas renders 4,096 cells, with a source-overlap filter, keyboard navigation and a numeric alternative. Each edit redraws the full small display. Million-row results measure the CPU engine only. A million-cell UI would require server-side aggregation and viewport tiles. The local benchmarks did not justify introducing GPU execution, Rust, Docker or remote infrastructure.
