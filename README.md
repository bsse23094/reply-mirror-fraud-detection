# Switchpoint | fraud triage

Formerly Reply Mirror. Should a reviewer hold this payment, release it, or get one more fact? Switchpoint shows which evidence could change the recommendation. No payments are executed.

Run from this folder on Windows with Python 3.11. The replay and tests use only the standard library, synthetic data and scripted interpretations. No Docker, keys, downloads or provider calls.

```powershell
python replay.py demo
python replay.py benchmark
python -m unittest -v
```

## 90-second demo

Run `python replay.py demo`. The three decisions and bonus failure come from the same full cohort, so selecting examples does not move the legacy threshold.

- **0-20s | groceries-0**. Both possible readings lead to release. The old pipeline spends one call identifying a routine grocery notice. Switchpoint skips it.
- **20-45s | redirect-0**. Behavior 0.64 and geo 0.16 give 0.448. A routine note would release. A diversion instruction would hold. Read the quoted instruction about a replacement account. The scripted model selects diversion and the score becomes 0.60032. The legacy cap cuts it to 0.45. Confirm the payee independently.
- **45-65s | silent-0**. The same question matters, but there is no linked message to read. Spend zero calls. Review the payee through a previously verified contact.
- **65-90s | stealth-0**. Both systems release a fraudulent renewal. Low scores stay low even with the maximum text boost. Next, test whether recent device enrollment helps identify these cases. The gate saves calls but cannot discover facts outside its evidence.

## What actually ran

At commit `8c44526`, pytest collected no tests. Run `python legacy_replay.py` to reproduce the pre-edit probe. Three linked users triggered three scripted classifications, yielding 0.134, 0.45 and 1.0. Replaying the first transaction alone flagged it at 0.134 despite a 0.50 floor. The forced flag and calls that cannot change a verdict motivated this change.

There is no LangGraph dependency or conditional graph. In main.py a loop catches agent failures and continues. Ingest links senders to transactions and uses names for messages. Behavior scores spending patterns. Geo compares GPS and travel, previously representing missing observations as zero. Comms sends up to 15 messages per linked user on cache miss and applies the result to every transaction for that user. Invalid JSON can trigger a fallback model. Audio classifies recordings separately. Fusion multiplies (0.6 behavior + 0.4 geo) by (1 + 0.4 comms + 0.2 audio), capped at 0.45 if geo < 0.30 and behavior < 0.70. Decision applies a cohort Otsu cutoff floored at 0.50 and forces a flag if none qualify.

Legacy Langfuse starts a session trace and logs generations including input, output, token counts and latency. Cache hits bypass generation logging. No per-case route or decision spans exist. The offline test captures HTTP fallback events and verifies trace linkage. SDK delivery and remote ingestion are unverified. Switchpoint writes local receipts.

## Design choice

| Option | Reviewer benefit | Measurable upside | Runtime | Main risk |
|---|---|---|---|---|
| Rules only | Simple score | Zero calls | Cheapest | Misses payment instructions |
| Interpret every case | Same action logic and quotes | Reference for decisions with unrestricted calls | One call per case | Empty or irrelevant context |
| Switchpoint | Names the pivotal fact and next check | Same actions as unrestricted on replay | 52 of 120 calls | Incorrect bounds can skip useful evidence |

The candidate keeps the transaction base and uses two scenarios, routine (base) and diversion (base times 1.34, capped at 1). The multiplier is the legacy text boost with susceptibility fixed at 0.5 and full text risk. It removes the weak-geo cap and forced flag. These are policy scores, not probabilities. Release below 0.46, hold at or above 0.54, review between. Missing structured observations or a behavior/geo gap of at least 0.65 require review. The margin and disagreement cutoff are engineering assumptions.

If the two actions match, skip interpretation. Otherwise ask only whether the linked message directs payment diversion. Require an exact supporting quote. A matching substring cannot prove the interpretation is correct. Ignore confidence. Missing pivotal text, unclear answers, invalid quotes, timeout, malformed output and exhausted budget route to review. Receipts separate transaction scores and message references from scenario scores and model interpretation.

## Frozen replay

30 synthetic families in cases.csv, four variants each, seed 23094, 60 fraud and 60 legitimate. Every family is evaluation only. There is no training or tuning split because nothing was fit. Keep entire families together in future splits. The margin sweep is descriptive. Labels are authored scenarios, not independent production validation. The script maps message text to a fixed response, including wrong answers and failures. Truth is used only for scoring. One distinct user per case, prelinked SMS where available, no audio, cold cache. Shared users or warm caches could reverse call savings.

The replay starts after structured scoring. It runs the original Comms, Fusion and Decision agents in temporary SQLite with a stub classifier. Rules bypass Comms. Scripted routine/diversion/unclear map to 0/1/0.5 for legacy, including 0.5 after malformed output. Timeouts exercise its profile fallback. Calls count logical requests, excluding retries. Always requests interpretation even with no text. Ungated requests it for every complete case with text and retains all decision safeguards. Comparing ungated with Switchpoint isolates the call gate.

| Policy | Missed | False holds | Review | Errors/auto | Calls | Rate | Est. USD/1k | p50/p95 us |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rules | 40 | 12 | 0 | 52/120 | 0 | 0% | 0 | 0.70/1.40 |
| Legacy | 31 | 19 | 0 | 50/120 | 92 | 76.7% | .767 | 1.10/1.70 |
| Always | 15 | 9 | 47 | 24/73 | 120 | 100% | 1.000 | 4.00/8.20 |
| Ungated | 15 | 9 | 47 | 24/73 | 88 | 73.3% | .733 | 3.90/5.00 |
| Switchpoint | 15 | 9 | 47 | 24/73 | 52 | 43.3% | .433 | 3.50/6.30 |

Review is neither a correct prediction nor an automatic error. On the same 73 automatic cases, legacy made 28 errors versus 24. Of the 26 fewer errors overall, 22 were deferred. The gate alone saves 36 calls and changes zero actions. At margins 0, .04, .08 and .12, review rises from 33 to 47, 62 and 74 while errors fall from 32/87 to 24/73, 14/58 and 12/46.

Timing is measured local per-case decision compute in microseconds over 41 passes, excluding ingestion, I/O, prompts, network and fitting the cohort threshold. The legacy timing function uses the frozen cutoff and verifies each action against the agent replay. Cost assumes an illustrative USD 0.001 per logical call and excludes review labor. No provider charges or provider latency were measured.

## Existing dataset path

For the original dataset format install `python -m pip install -r requirements.txt` in a virtual environment. Set VALIDATION_DATA_DIR in .env to a synthetic challenge folder with transactions.csv, users.json, locations.json, sms.json and mails.json. Use a disposable local SQLite database (leave DATABASE_URL empty). Ingest clears dataset tables before loading.

- `python main.py --triage` runs ingest, behavior and geo, then writes output/receipts.jsonl alongside the configured OUTPUT_FILE. Default budget is zero. Only an explicit positive --model-budget with OPENROUTER_API_KEY enables paid text calls. Attempts consume the batch budget in timestamp order. Audio is excluded. The adapter accepts a single same-user message containing the exact transaction ID in the preceding 24 hours. Multiple matches require review. Real linkage coverage is unknown.
- `python main.py` retains the original default and writes flagged transaction IDs to output/fraud_ids.txt. It requires an OpenRouter key and can incur charges. Synthetic evidence alone is insufficient to replace that default.
