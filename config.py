import os
import ulid
from dotenv import load_dotenv

load_dotenv()

TEAM_NAME = os.getenv("TEAM_NAME", "REPLY")
SESSION_ID = ""


def initialize_session_id(force_new: bool = False) -> str:
    """Generate one master session ID per run and reuse it globally."""
    global SESSION_ID
    if SESSION_ID and not force_new:
        return SESSION_ID

    team = (TEAM_NAME or "REPLY").strip().replace(" ", "-")
    SESSION_ID = f"{team}-{ulid.new().str}"
    return SESSION_ID

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE    = "https://openrouter.ai/api/v1"

LANGFUSE_HOST       = os.getenv("LANGFUSE_HOST", "https://challenges.reply.com/langfuse")
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")

DATABASE_URL = os.getenv("DATABASE_URL", "")

DATASET = os.getenv("DATASET", "validation")

_train_dir = os.getenv("TRAIN_DATA_DIR",
    "../Deus+Ex+-+train/Deus Ex - train")
_val_dir   = os.getenv("VALIDATION_DATA_DIR",
    "../Deus+Ex+-+validation/Deus Ex - validation")

DATA_DIR = _val_dir if DATASET == "validation" else _train_dir

OUTPUT_FILE = os.getenv("OUTPUT_FILE", "./output/fraud_ids.txt")

# Model routing — all IDs verified against OpenRouter /api/v1/models
MODEL_PRIMARY   = "google/gemini-2.5-flash-lite"   # primary workhorse (cheap, fast)
MODEL_FALLBACK  = "openai/gpt-4o-mini"             # fallback for comms/text
MODEL_HEAVY     = "anthropic/claude-3.7-sonnet"    # edge-cases only, not in main loop
MODEL_AUDIO     = "openai/gpt-4o-audio-preview"    # native audio input (MP3 base64)

# Agent weights for fusion
WEIGHT_BEHAVIOR = 0.35
WEIGHT_GEO      = 0.25
WEIGHT_COMMS    = 0.25
WEIGHT_AUDIO    = 0.15
