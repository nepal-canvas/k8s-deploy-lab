"""Gemini via REST – no SDK. Returns parsed JSON; falls back to Flash-Lite on 429."""
import json
import re
import time

import requests

from . import config

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"


_FAIL_BUDGET = {"spent": 0.0}
FAIL_BUDGET_S = 360   # at most 6 min per run waiting on Gemini errors, then give up loudly


def ask_json(system: str, user: str, temperature=0.4) -> dict:
    last = None
    for model in config.GEMINI_MODELS + ["__wait__"] + config.GEMINI_MODELS:  # Dec 3: one more round after a pause when every model is busy (503) or out of quota
        if model == "__wait__":
            time.sleep(30); _FAIL_BUDGET["spent"] += 30
            continue
        for attempt in range(2):
            if _FAIL_BUDGET["spent"] > FAIL_BUDGET_S:
                raise RuntimeError(f"Gemini keeps failing (quota/key?), giving up: {last}")
            try:
                r = requests.post(
                    URL.format(model=model, key=config.GEMINI_API_KEY),
                    json={
                        "system_instruction": {"parts": [{"text": system}]},
                        "contents": [{"role": "user", "parts": [{"text": user}]}],
                        "generationConfig": {"temperature": temperature,
                                             "responseMimeType": "application/json"},
                    },
                    timeout=60,
                )
                if r.status_code >= 500:   # Gemini overloaded: another model is faster than waiting
                    last = f"{r.status_code}"; print(f"[llm] {model}: {last}, trying next model"); break
                if r.status_code == 429:
                    last = f"429 {r.text[:150]}"; print(f"[llm] {model}: {last}")
                    time.sleep(20); _FAIL_BUDGET["spent"] += 20
                    break  # try the next model instead of waiting on this one
                if r.status_code in (400, 403, 404):
                    last = f"{r.status_code} {r.text[:150]}"; print(f"[llm] {model}: {last}"); break  # next model
                r.raise_for_status()
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                text = re.sub(r"^```(json)?|```$", "", text.strip(), flags=re.M).strip()
                return json.loads(text)
            except requests.exceptions.Timeout:
                last = "timeout"; print(f"[llm] {model}: no answer in 60 s, trying next model")
                _FAIL_BUDGET["spent"] += 60
                break
            except Exception as e:
                last = str(e)[:200]; print(f"[llm] {model}: {last}")
                time.sleep(5); _FAIL_BUDGET["spent"] += 5
    raise RuntimeError(f"Gemini failed: {last}")


VISION_MODELS = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-flash-latest"]  # lite first: more free requests/min


def ask_image(prompt: str, jpeg: bytes, temperature=0.0) -> dict:
    """One image + a question -> parsed JSON. Raises on failure (callers fail open).
    Kept cheap on purpose: one try per model, short timeout, no waiting on 429 (the caller has a time budget)."""
    import base64
    last = None
    for model in VISION_MODELS:
        try:
            r = requests.post(
                URL.format(model=model, key=config.GEMINI_API_KEY),
                json={"contents": [{"role": "user", "parts": [
                    {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}},
                    {"text": prompt}]}],
                      "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}},
                timeout=20)
            if r.status_code >= 400:
                last = f"{model} {r.status_code}"; continue
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(re.sub(r"^```(json)?|```$", "", text.strip(), flags=re.M).strip())
        except Exception as e:
            last = f"{model} {str(e)[:80]}"
    raise RuntimeError(f"Gemini vision failed: {last}")
