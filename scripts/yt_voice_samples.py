"""Male narrator samples for the long-form YouTube channel.

Reads explained/voice_sample.txt, voices it with a few Gemini voices (plus one free Microsoft
Nepali voice) and writes one MP3 per voice to out/voices/. Uses GEMINI_API_KEY_YT when set, so the
samples do not eat into the Reels' daily voice quota; falls back to GEMINI_API_KEY.
The key is only sent in the request header and never printed.
"""
import asyncio
import base64
import os
import subprocess
import sys
from pathlib import Path

import requests

VOICES = ["Charon", "Orus", "Algenib", "Iapetus"]          # calm, firm, deep, clear
MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
STYLE = ("A serious Nepali documentary narrator telling a true business story: calm, confident and "
         "measured; clear emphasis on names and numbers; short dramatic pause before each big reveal; "
         "natural and human, never robotic, never rushed.")
OUT = Path("out/voices")


def gemini(text: str, voice: str, key: str, mp3: Path) -> str:
    body = {"contents": [{"parts": [{"text": text, "speech_metadata": {"style": STYLE}}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    for model in MODELS:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=180)
        except requests.RequestException as e:
            print(f"[voices] {voice} {model}: request failed ({type(e).__name__})")
            continue
        if r.status_code == 400 and "speech_metadata" in r.text:   # older models: no style field
            body["contents"][0]["parts"][0].pop("speech_metadata", None)
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=180)
        if r.status_code != 200:
            print(f"[voices] {voice} {model}: HTTP {r.status_code}")
            continue
        part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        rate = 24000
        for kv in part.get("mimeType", "").split(";"):
            if kv.strip().startswith("rate="):
                rate = int(kv.split("=")[1])
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1",
                        "-i", "pipe:0", "-af", "loudnorm=I=-16:TP=-1.5", "-b:a", "160k", str(mp3)],
                       input=base64.b64decode(part["data"]), check=True)
        return model
    return ""


async def edge(text: str, mp3: Path):
    import edge_tts
    await edge_tts.Communicate(text, "ne-NP-SagarNeural", rate="-8%").save(str(mp3))


def main():
    text = Path("explained/voice_sample.txt").read_text(encoding="utf-8").strip()
    key = os.environ.get("GEMINI_API_KEY_YT") or os.environ.get("GEMINI_API_KEY") or ""
    print(f"[voices] key source: {'GEMINI_API_KEY_YT' if os.environ.get('GEMINI_API_KEY_YT') else 'GEMINI_API_KEY'}")
    OUT.mkdir(parents=True, exist_ok=True)
    made = 0
    for i, voice in enumerate(VOICES):
        mp3 = OUT / f"{'ABCD'[i]}_{voice}.mp3"
        model = gemini(text, voice, key, mp3) if key else ""
        print(f"[voices] {mp3.name}: {'ok via ' + model if model else 'failed'}")
        made += bool(model)
    try:
        asyncio.run(edge(text, OUT / "E_Sagar_free.mp3"))
        print("[voices] E_Sagar_free.mp3: ok via edge-tts")
        made += 1
    except Exception as e:
        print(f"[voices] E_Sagar_free.mp3: failed ({type(e).__name__})")
    sys.exit(0 if made else 1)


if __name__ == "__main__":
    main()
