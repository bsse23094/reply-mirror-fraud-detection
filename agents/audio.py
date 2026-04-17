"""
AudioRiskAgent (LLM-based): Analyzes phone call recordings for social engineering.

Primary path:
  - Reads MP3 file as bytes → base64 encodes it
  - Sends to google/gemini-2.5-flash-lite via OpenRouter using inline_data format
    (Gemini natively supports audio/mp3 as inline base64 multimodal content)
  - Model transcribes AND classifies in a single call
  - Result cached by filename hash

Fallback (if audio API fails):
  - Score based on call volume, odd-hour patterns, and user phishing susceptibility
  - Capped at 0.5 (lower confidence without content)
"""
import base64
import os
import time
from datetime import datetime
from collections import defaultdict

import requests
import config
import db
import langfuse_tracer as lf
from agents.base import Agent

_session = requests.Session()
_session.headers.update({
    "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
    "Content-Type":  "application/json",
    "HTTP-Referer":  "https://reply-fraud-detection",
    "X-Title":       "Reply AI Fraud Detection",
})

_AUDIO_PROMPT = (
    "You are a fraud detection specialist. Listen to this phone call recording "
    "and evaluate it for social engineering or vishing (voice phishing) indicators:\n"
    "- Impersonating banks, government, tech support, or utilities\n"
    "- Creating urgency (account suspended, legal action, limited time offer)\n"
    "- Requesting PINs, passwords, OTPs, wire transfers, or gift cards\n"
    "- Instructing the customer to keep the call secret\n"
    "- Claiming to reverse fraudulent charges (needs account access)\n\n"
    "Return ONLY valid JSON with this exact structure:\n"
    '{"scam_probability": 0.0, "reason_code": "SAFE", "confidence": 0.9, '
    '"transcript_summary": "brief summary"}\n\n'
    "scam_probability: 0.0 (legitimate) to 1.0 (definite vishing)\n"
    "reason_code: VISHING | IMPERSONATION | SOCIAL_ENGINEERING | URGENCY | SAFE | UNKNOWN"
)


def _call_audio_llm(file_path: str) -> dict | None:
    """Send MP3 to Gemini via OpenRouter using inline base64 audio content."""
    cache_key = f"audio-gemini::{file_path}"
    cached = db.cache_get(cache_key)
    if cached:
        import json
        try:
            return json.loads(cached)
        except Exception:
            pass

    try:
        with open(file_path, "rb") as f:
            audio_bytes = f.read()
    except OSError:
        return None

    audio_b64 = base64.b64encode(audio_bytes).decode("ascii")

    # Gemini multimodal format: inline_data for audio passed via OpenRouter
    payload = {
        "model": config.MODEL_PRIMARY,   # google/gemini-2.5-flash-lite
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": _AUDIO_PROMPT,
                    },
                    {
                        # OpenRouter passes this to Gemini as inline_data
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:audio/mp3;base64,{audio_b64}",
                        },
                    },
                ],
            }
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": 200,
        "session_id": config.SESSION_ID,
    }

    t0 = time.time()
    try:
        resp = _session.post(
            f"{config.OPENROUTER_BASE}/chat/completions",
            json=payload,
            headers={"X-Session-ID": config.SESSION_ID},
            timeout=90,
        )
    except Exception as e:
        print(f"    [!] Audio API request failed: {e}")
        return None

    latency_ms = int((time.time() - t0) * 1000)

    if resp.status_code != 200:
        print(f"    [!] Audio API {resp.status_code}: {resp.text[:120]}")
        return None

    data = resp.json()
    if not data.get("choices"):
        return None

    raw = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})

    lf.log_generation(
        name="audio-classify",
        model=config.MODEL_PRIMARY,
        input_msgs=[{"role": "user", "content": f"[MP3: {os.path.basename(file_path)}]"}],
        output=raw,
        usage=usage,
        latency_ms=latency_ms,
    )

    import json
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        result = {"scam_probability": 0.3, "reason_code": "UNKNOWN", "confidence": 0.2}

    result.setdefault("scam_probability", 0.3)
    result.setdefault("reason_code", "UNKNOWN")
    result.setdefault("confidence", 0.5)

    db.cache_set(cache_key, config.MODEL_PRIMARY, json.dumps(result))
    return result


class AudioRiskAgent(Agent):
    name = "AudioRiskAgent"

    def run(self):
        audio_rows = db.fetchall(
            "SELECT a.id, a.filename, a.user_biotag, a.call_ts, a.file_path, "
            "       u.phishing_prob "
            "FROM audio_calls a "
            "LEFT JOIN users u ON u.biotag = a.user_biotag "
            "WHERE a.user_biotag != '' "
            "ORDER BY a.user_biotag, a.call_ts"
        )

        if not audio_rows:
            print("    No linked audio files found")
            return

        by_user: dict[str, list[dict]] = defaultdict(list)
        for row in audio_rows:
            by_user[row["user_biotag"]].append(row)

        scored = 0
        for biotag, calls in by_user.items():
            score = self._score_user(biotag, calls)
            db.execute(
                "UPDATE risk_scores SET audio_score=? WHERE user_biotag=?",
                (round(score, 4), biotag),
            )
            scored += 1

        print(f"    Scored audio for {scored} users")

    # ------------------------------------------------------------------ #

    def _score_user(self, biotag: str, calls: list[dict]) -> float:
        phishing_prob = float(calls[0].get("phishing_prob") or 0.5)
        call_scores: list[float] = []
        any_success = False

        for call in calls:
            result = _call_audio_llm(call["file_path"])
            if result:
                any_success = True
                s = float(result.get("scam_probability", 0.0))
                call_scores.append(s)
                fname = call["filename"]
                reason = result.get("reason_code", "?")
                safe = fname.encode("ascii", "replace").decode("ascii")
                print(f"    {safe}: score={s:.3f} ({reason})")
            time.sleep(0.2)  # gentle rate limiting

        if any_success and call_scores:
            avg  = sum(call_scores) / len(call_scores)
            peak = max(call_scores)
            return min(1.0, 0.5 * peak + 0.5 * avg)

        # Fallback: metadata heuristic
        return self._fallback_score(calls, phishing_prob)

    @staticmethod
    def _fallback_score(calls: list[dict], phishing_prob: float) -> float:
        n = len(calls)
        odd_hours = 0
        for c in calls:
            ts = c.get("call_ts", "")
            if ts:
                try:
                    h = datetime.fromisoformat(ts).hour
                    if h < 6 or h >= 22:
                        odd_hours += 1
                except ValueError:
                    pass
        odd_ratio    = odd_hours / n if n > 0 else 0.0
        volume_score = min(1.0, n / 10.0)
        combined     = 0.4 * volume_score + 0.3 * phishing_prob + 0.3 * odd_ratio
        return round(min(0.5, combined), 4)  # cap fallback at 0.5
