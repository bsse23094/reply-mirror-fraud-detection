# Engineering log

1. Reproduced the clean baseline at 253f5cc on Python 3.11.9. Seven tests passed. The 120-case replay returned 15 misses, nine false holds, 47 reviews and 52 requests. The original single-case probe forced a fraud flag at 0.134. Created a dedicated local branch.
2. Compared full replay, explicit alternative proofs, incremental solving and compiled decision diagrams. Kept full replay as a correctness reference. Rejected eager support enumeration and unbounded policy width. Checkpoint 45bb6d4 includes the compiler, versioned evidence and independent checker.
3. Connected the fraud adapter, second domain, browser timeline and planner. On seed 97 the cost ranking reached 50.81% of the optimum. Added two resource rankings and tested on 20 further seeds. Kept an XOR failure as a regression example. Checkpoint 18f9f50 contains the initial integrated measurements.
4. Measured sparse and global changes in separate processes. Sparse updates were cheap. Global propagation lost to a compiled scan without change reporting. Reached ten million dependency postings under high sharing in a separate run. The captured large results precede a final generation counter added to reject stale planning caches. Rechecked the normal benchmark after that guard.
5. Verified positive, negative and inconclusive branches in the browser. Checked proof export, checkpoint reload, modified-receipt rejection and the documented time example. The final suite has 23 tests. The Windows demo uses local HTTP only.

## Next experiments

- Benchmark a dense scan including equivalent affected and changed lists before implementing adaptive dispatch.
- Compare long streams of single-event revisions with chunked persistent journals. Current outer tuple copies grow linearly in batch count.
- Test independently labeled cases with repeated message bindings and correlated outcomes. Calibrate costs and estimate error consequences before optimizing for financial value.
- Evaluate exact search with admissible bounds on workloads with complementary observations. Greedy rankings can miss all useful pairs.
- Add authenticated checkpoint roots, durable multi-writer transactions and replayable policy migrations before treating this as an operational audit system.
