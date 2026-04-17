# Reply Mirror Fraud Detection

An AI-assisted fraud detection pipeline built for the Reply Mirror challenge.  
This project combines deterministic anomaly detection with selective LLM analysis to flag suspicious users while controlling token usage and runtime cost.

## What This Repository Does

The pipeline ingests multi-modal customer data and produces fraud predictions in a single pass:

- Transaction and profile signals from CSV/JSON
- Geo and behavioral anomaly scoring using deterministic methods
- Communication risk analysis from SMS/email content (LLM)
- Optional audio/vishing risk analysis from call recordings (LLM)
- Final fusion + thresholding to emit a fraud ID list

Main output:

- `output/fraud_ids.txt` (one suspicious user ID per line)

## Architecture Overview

The system follows a credit-aware multi-agent design where expensive model calls are used only when useful.

### Agent Graph

1. `IngestAgent`
	- Loads source datasets into SQLite for efficient downstream access.
2. `BehaviorAgent` (non-LLM)
	- Detects spending velocity anomalies, outlier behavior, and abrupt balance/amount changes.
3. `GeoAgent` (non-LLM)
	- Computes impossible travel and location mismatch signals.
4. `CommsRiskAgent` (LLM)
	- Scores phishing/social-engineering patterns in SMS and email data.
5. `AudioRiskAgent` (LLM)
	- Scores vishing patterns from audio call transcripts/content.
6. `FusionAgent` (non-LLM)
	- Combines behavior + geo base score, then amplifies with comms/audio risk.
7. `DecisionAgent` (non-LLM)
	- Applies adaptive thresholding and writes final user IDs.

### Fusion Logic

```text
base   = 0.60 * behavior_score + 0.40 * geo_score
boost  = 1 + 0.40 * comms_score + 0.20 * audio_score
fusion = min(1.0, base * boost)

Guard: if geo < 0.30 and behavior < 0.70 -> cap at 0.45
```

Thresholding uses Otsu-style separation with a minimum floor (implementation-defined in `agents/decision.py`).

## Repository Structure

```text
.
|-- agents/
|   |-- ingest.py
|   |-- behavior.py
|   |-- geo.py
|   |-- comms.py
|   |-- audio.py
|   |-- fusion.py
|   `-- decision.py
|-- output/
|   `-- .gitkeep
|-- config.py
|-- db.py
|-- llm.py
|-- langfuse_tracer.py
|-- main.py
|-- requirements.txt
`-- RUN_INSTRUCTIONS.md
```

## Quick Start

### 1. Prerequisites

- Python 3.10+
- `pip`
- API key for your configured LLM provider (OpenRouter in current setup)

### 2. Install

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure Environment

Create `.env` from `.env.example` and set required variables:

```bash
copy .env.example .env
```

At minimum, configure your LLM key and dataset mode.

### 4. Run

```bash
python main.py
```

The script writes predictions to `output/fraud_ids.txt`.

## Dataset Notes

The challenge data is expected to be available in sibling folders (for example, train/validation packs in the parent workspace).  
If you move this repository, update path settings in your environment/config to match your local data layout.

## Cost and Performance Strategy

- Deterministic agents run first and cheaply on all users.
- LLM calls are constrained to higher-risk cases to reduce token spend.
- Local SQLite cache avoids recomputing repeated model analysis across reruns.

This makes iterative experimentation practical even with large datasets.

## Observability

`langfuse_tracer.py` integrates tracing so each run can be inspected by session ID, including per-step behavior and model interactions.

## Security and Hygiene

- `.env` is intentionally ignored by git.
- Local cache databases are ignored.
- Generated outputs are ignored except `output/.gitkeep`.

Before publishing, verify no API keys or private data files are tracked.

## Troubleshooting

- Import errors: ensure your virtual environment is active and dependencies installed.
- Missing outputs: verify dataset path/config and inspect console logs for failed agent stages.
- LLM failures: confirm API key, provider availability, and model names in config.

## Tech Stack

- Python
- SQLite
- Requests
- python-dotenv
- Langfuse (tracing)
- Multi-agent orchestration with deterministic + LLM components

## License

No explicit license file is included yet. Add one before open-source distribution.
