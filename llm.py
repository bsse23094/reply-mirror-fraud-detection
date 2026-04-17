"""
OpenRouter HTTP client with session_id injection, LLM cache, and Langfuse tracing.
"""
import json
import time
import requests
import config
import db
import langfuse_tracer as lf

_session = requests.Session()
_session.headers.update({
    "Authorization":  f"Bearer {config.OPENROUTER_API_KEY}",
    "Content-Type":   "application/json",
    "HTTP-Referer":   "https://reply-fraud-detection",
    "X-Title":        "Reply AI Fraud Detection",
})


def classify(content: str, model: str = config.MODEL_PRIMARY,
             agent_name: str = "unknown") -> dict:
    """
    Classify content for fraud/scam risk. Returns:
      {"scam_probability": float, "reason_code": str, "confidence": float}
    Uses LLM cache to avoid duplicate token spend.
    """
    cache_key = f"{model}::{content}"
    cached = db.cache_get(cache_key)
    if cached:
        try:
            return json.loads(cached)
        except Exception:
            pass

    system_prompt = (
        "You are a fraud detection classifier for a financial security system. "
        "Analyze the provided content and return ONLY valid JSON with this structure:\n"
        '{"scam_probability": 0.0, "reason_code": "SAFE", "confidence": 0.9}\n'
        "scam_probability: 0.0 (completely safe) to 1.0 (definite fraud/scam)\n"
        "reason_code must be one of: PHISHING, URGENCY, IMPERSONATION, "
        "SOCIAL_ENGINEERING, VISHING, MONEY_MULE, SAFE, UNKNOWN\n"
        "Do not include any explanation — only the JSON object."
    )

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": content},
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": 120,
        "session_id": config.SESSION_ID,
    }

    t0 = time.time()
    resp = _session.post(
        f"{config.OPENROUTER_BASE}/chat/completions",
        json=payload,
        headers={"X-Session-ID": config.SESSION_ID},
        timeout=45,
    )
    latency_ms = int((time.time() - t0) * 1000)

    if resp.status_code != 200:
        raise RuntimeError(f"OpenRouter {resp.status_code}: {resp.text[:200]}")

    data = resp.json()
    raw = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})

    lf.log_generation(
        name=f"{agent_name}-classify",
        model=model,
        input_msgs=payload["messages"],
        output=raw,
        usage=usage,
        latency_ms=latency_ms,
    )

    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        # Retry with fallback model if primary failed to return JSON
        if model != config.MODEL_FALLBACK:
            return classify(content, model=config.MODEL_FALLBACK, agent_name=agent_name)
        result = {"scam_probability": 0.5, "reason_code": "UNKNOWN", "confidence": 0.3}

    result.setdefault("scam_probability", 0.5)
    result.setdefault("reason_code", "UNKNOWN")
    result.setdefault("confidence", 0.5)

    db.cache_set(cache_key, model, json.dumps(result))
    return result


def transcribe_audio(file_path: str) -> str | None:
    """
    Transcribe an MP3 file using OpenRouter Whisper.
    Returns transcript string or None on failure.
    """
    cache_key = f"whisper::{file_path}"
    cached = db.cache_get(cache_key)
    if cached:
        return cached

    try:
        with open(file_path, "rb") as f:
            audio_bytes = f.read()
    except OSError:
        return None

    files = {
        "file": (file_path.split("/")[-1], audio_bytes, "audio/mpeg"),
        "model": (None, config.MODEL_WHISPER),
    }
    headers = {
        "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
        "HTTP-Referer":  "https://reply-fraud-detection",
        "X-Title":       "Reply AI Fraud Detection",
        "X-Session-ID":  config.SESSION_ID,
    }

    t0 = time.time()
    try:
        resp = requests.post(
            f"{config.OPENROUTER_BASE}/audio/transcriptions",
            files=files,
            headers=headers,
            timeout=120,
        )
    except Exception as e:
        print(f"    [!] Whisper request failed: {e}")
        return None

    latency_ms = int((time.time() - t0) * 1000)

    if resp.status_code != 200:
        print(f"    [!] Whisper {resp.status_code}: {resp.text[:100]}")
        return None

    transcript = resp.json().get("text", "")
    lf.log_generation(
        name="audio-transcribe",
        model=config.MODEL_WHISPER,
        input_msgs=[{"role": "user", "content": f"[audio file: {file_path}]"}],
        output=transcript,
        usage={},
        latency_ms=latency_ms,
    )

    db.cache_set(cache_key, config.MODEL_WHISPER, transcript)
    return transcript


def batch_classify_texts(texts: list[str], model: str,
                          agent_name: str) -> list[dict]:
    """Classify a list of texts, one call each (cached)."""
    results = []
    for text in texts:
        if not text.strip():
            results.append({"scam_probability": 0.0, "reason_code": "SAFE", "confidence": 1.0})
            continue
        try:
            r = classify(text, model=model, agent_name=agent_name)
            results.append(r)
        except Exception as e:
            print(f"    [!] LLM error: {e}")
            results.append({"scam_probability": 0.3, "reason_code": "UNKNOWN", "confidence": 0.2})
        time.sleep(0.15)  # gentle rate limiting
    return results
