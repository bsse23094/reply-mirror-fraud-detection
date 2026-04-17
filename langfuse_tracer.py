"""
Fire-and-forget Langfuse HTTP tracing.
Failures are swallowed so they never block the pipeline.
"""
import base64
import datetime
import uuid
import requests
from langfuse import Langfuse
import config

_AUTH = base64.b64encode(
    f"{config.LANGFUSE_PUBLIC_KEY}:{config.LANGFUSE_SECRET_KEY}".encode()
).decode()

_ENDPOINT = f"{config.LANGFUSE_HOST}/api/public/ingestion"
_TRACE_ID = ""
_SESSION_ID = ""
_CLIENT = None
_TRACE_CLIENT = None

if config.LANGFUSE_PUBLIC_KEY and config.LANGFUSE_SECRET_KEY:
    try:
        _CLIENT = Langfuse(
            public_key=config.LANGFUSE_PUBLIC_KEY,
            secret_key=config.LANGFUSE_SECRET_KEY,
            host=config.LANGFUSE_HOST,
        )
    except Exception:
        _CLIENT = None


def _send(payload: dict):
    try:
        requests.post(
            _ENDPOINT,
            json=payload,
            headers={"Authorization": f"Basic {_AUTH}", "Content-Type": "application/json"},
            timeout=8,
        )
    except Exception:
        pass


def start_session_trace(session_id: str, trace_name: str = "fraud-pipeline-run") -> str:
    """Create one Langfuse trace carrying the required sessionId for this run."""
    global _TRACE_ID, _SESSION_ID, _TRACE_CLIENT
    _TRACE_ID = str(uuid.uuid4())
    _SESSION_ID = session_id
    _TRACE_CLIENT = None

    if _CLIENT is not None:
        try:
            _TRACE_CLIENT = _CLIENT.trace(
                id=_TRACE_ID,
                name=trace_name,
                session_id=session_id,
            )
            return _TRACE_ID
        except Exception:
            _TRACE_CLIENT = None

    event = {
        "id": str(uuid.uuid4()),
        "type": "trace-create",
        "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
        "body": {
            "id": _TRACE_ID,
            "name": trace_name,
            "sessionId": session_id,
        },
    }
    _send({"batch": [event]})
    return _TRACE_ID


def log_generation(name: str, model: str, input_msgs: list,
                   output: str, usage: dict, latency_ms: int):
    global _TRACE_ID
    if not _TRACE_ID:
        start_session_trace(config.SESSION_ID)

    if _TRACE_CLIENT is not None:
        try:
            _TRACE_CLIENT.generation(
                id=str(uuid.uuid4()),
                name=name,
                model=model,
                input=input_msgs,
                output=output,
                usage={
                    "input": usage.get("prompt_tokens", 0),
                    "output": usage.get("completion_tokens", 0),
                },
                metadata={"latency_ms": latency_ms},
            )
            return
        except Exception:
            pass

    gen_id = str(uuid.uuid4())
    event = {
        "id":        str(uuid.uuid4()),
        "type":      "generation-create",
        "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
        "body": {
            "id":        gen_id,
            "traceId":   _TRACE_ID,
            "name":      name,
            "model":     model,
            "input":     input_msgs,
            "output":    {"content": output},
            "usage": {
                "input":  usage.get("prompt_tokens", 0),
                "output": usage.get("completion_tokens", 0),
            },
            "metadata": {"latency_ms": latency_ms},
        },
    }
    _send({"batch": [event]})


def flush():
    if _CLIENT is None:
        return
    try:
        _CLIENT.flush()
    except Exception:
        pass


def get_master_session_id() -> str:
    return _SESSION_ID
