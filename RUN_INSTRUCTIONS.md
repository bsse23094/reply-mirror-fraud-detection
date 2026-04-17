# Reply Mirror Fraud Detection — Run Instructions

## Setup

```bash
cd fraud-detection
pip install requests python-dotenv
cp .env.example .env
# Edit .env — set OPENROUTER_API_KEY
```

## Run

```bash
python main.py
```

Output: `./output/fraud_ids.txt`

## Dataset Switch

Edit `.env`:
```
DATASET=validation   # default
DATASET=train        # for training set
```

## Re-run Without LLM Costs

The SQLite cache (`fraud_cache.db`) stores all LLM responses.
Subsequent runs hit zero new tokens for already-processed users.

To force a clean run:
```bash
rm fraud_cache.db
python main.py
```

## Architecture

| Agent | Type | Signal |
|---|---|---|
| IngestAgent | — | Loads CSV/JSON → SQLite |
| BehaviorAgent | Non-LLM | Z-score, IQR, velocity, balance drop |
| GeoAgent | Non-LLM | Haversine impossible travel, city mismatch |
| CommsRiskAgent | LLM (Gemini 2.5 Flash Lite) | SMS + email phishing classification |
| AudioRiskAgent | LLM (GPT-4o Audio) | MP3 call vishing classification |
| FusionAgent | Non-LLM | Amplifier fusion: base × comms_boost |
| DecisionAgent | Non-LLM | Otsu threshold → fraud_ids.txt |

## Fusion Formula

```
base   = 0.60 × behavior_score + 0.40 × geo_score
boost  = 1 + 0.40 × comms_score + 0.20 × audio_score
fusion = min(1.0, base × boost)

Guard: if geo < 0.30 AND behavior < 0.70 → cap at 0.45
```

## Threshold

Otsu's method with floor 0.50. Validation set: 203/1862 flagged (~10.9%).
Top signal: impossible travel (geo=1.0) → score > 0.70.
