# Switchpoint (formerly Reply Mirror) — Run instructions

## Offline demo and reproducible checks

From a fresh checkout of this repository, with Python 3.11 on Windows:

```powershell
python replay.py demo
python replay.py benchmark
python -m unittest -v
```

These commands use the standard library, synthetic cases and scripted interpretations. They do not require an API key or call a model provider. The frozen benchmark compares 120 synthetic cases: Switchpoint makes 52 scripted interpretation calls versus 88 for the ungated policy, with identical decisions. These counts are not measured provider charges or real-world fraud accuracy. See [README](README.md#frozen-replay) for the evaluation limitations. Run `python legacy_replay.py` for the historical offline probe.

## Optional dataset integration

Use a separate disposable checkout and synthetic challenge-format data only. Ingest clears dataset tables before loading. Do not connect a production or shared database, or reuse a checkout containing a valuable SQLite database or outputs.

Create a virtual environment and install dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Set the following environment variables for this process (adjust the synthetic dataset path). Keep credentials and data out of Git.

```powershell
$env:VALIDATION_DATA_DIR = "C:\path\to\synthetic-validation"
$env:DATASET = "validation"
$env:DATABASE_URL = ""
$env:OUTPUT_FILE = "./output/fraud_ids.txt"
$env:OPENROUTER_API_KEY = ""
$env:LANGFUSE_PUBLIC_KEY = ""
$env:LANGFUSE_SECRET_KEY = ""
.\.venv\Scripts\python.exe main.py --triage --model-budget 0
```

Keep any `.env` in this disposable checkout free of credentials and database connection strings. The dataset must include the existing challenge-format transactions.csv, users.json, locations.json, sms.json and mails.json. The triage adapter writes `output/receipts.jsonl` by default. A zero budget deliberately routes unresolved pivotal evidence to review instead of making paid text requests.

### Optional live interpretation

Only after reviewing the provider terms, data-sharing implications and costs, configure an authorized OpenRouter key privately and explicitly set a positive `--model-budget N`. This is a count of text interpretation attempts, not a currency cap. Use synthetic data and a small budget. Do not assume a cache guarantees zero costs.

## Legacy pipeline

The original `python main.py` path remains available for comparison. It can call remote model and tracing services, writes flagged IDs to the configured output file, and is not the no-key default demo. Keep legacy experiments isolated with synthetic data and explicitly authorized provider credentials. See the README for architecture, thresholds, and known limitations. Do not delete an existing cache or database to reproduce a run; start with a fresh disposable checkout instead.
