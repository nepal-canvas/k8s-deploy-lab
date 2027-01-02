"""Male narrator samples for the long-form YouTube channel.

Reads explained/voice_sample.txt (written the way a YouTuber talks, not like a news bulletin), voices it
with several Gemini voices in a conversational storyteller style, and writes two MP3s per voice to
out/voices/: the plain voice ("_voice") and the same voice mixed the way a finished video will sound
("_mix": light studio polish plus a quiet music bed that dips under the voice).
Uses only GEMINI_API_KEY_YT (the channel's own project), never the Reels' key.
The key is only sent in the request header and never printed.
"""
import base64
import os
import subprocess
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import visuals                      # noqa: E402  (shared downloader)
from pipeline.render import DUCK, MUSIC, _lufs    # noqa: E402  (same licensed tracks, ducking and loudness check as the Reels)

VOICES = ["Umbriel", "Algieba", "Zubenelgenubi", "Gacrux", "Alnilam"]   # easy-going, smooth, casual, mature, firm
MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
STYLE = ("A grown man with a deep, warm, resonant voice telling a true story to a friend over tea: laid-back, "
         "casual and unhurried, relaxed but confident, never shouting or selling. Everyday spoken Nepali, "
         "not a news bulletin or documentary announcer. Low, rich chest voice; easy natural rhythm with small "
         "breaths; a relaxed pause after each question; a hint of a smile and quiet surprise on the big numbers. "
         "Sound like a real person chatting, never robotic or read from paper.")
OUT = Path("out/voices")
MUSIC_LUFS = -34          # bed loudness: about 18 dB under the -16 LUFS voice
POLISH = ("highpass=f=70,equalizer=f=180:t=q:w=1:g=2,equalizer=f=3500:t=q:w=1.5:g=1.5,"
          "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=200,aecho=0.8:0.6:18:0.08")


def gemini(text: str, voice: str, key: str, wav: Path, timeout: int = 180, style: str = STYLE) -> str:
    """Voice `text` with one Gemini voice into a WAV; returns the model used, or '' on failure."""
    body = {"contents": [{"parts": [{"text": text, "speech_metadata": {"style": style}}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=timeout)
            if r.status_code == 400 and "speech_metadata" in r.text:   # older models: no style field
                body["contents"][0]["parts"][0].pop("speech_metadata", None)
                r = requests.post(url, headers={"x-goog-api-key": key}, json=body, timeout=timeout)
        except requests.RequestException as e:
            print(f"[voices] {voice} {model}: request failed ({type(e).__name__})")
            continue
        if r.status_code != 200:
            print(f"[voices] {voice} {model}: HTTP {r.status_code}")
            continue
        part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        rate = 24000
        for kv in part.get("mimeType", "").split(";"):
            if kv.strip().startswith("rate="):
                rate = int(kv.split("=")[1])
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1",
                        "-i", "pipe:0", str(wav)], input=base64.b64decode(part["data"]), check=True)
        return model
    return ""


def music_bed(path: Path) -> bool:
    """Download one calm licensed track (the Reels' list); False if none can be had."""
    for url in MUSIC["calm"]:
        try:
            visuals.download(url, path)
            if path.stat().st_size > 100_000:
                return True
        except Exception as e:
            print(f"[voices] music download failed ({type(e).__name__})")
    return False


def duration(path: Path) -> float:
    """Length of an audio file in seconds (ffprobe)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def export(wav: Path, stem: str, bed: Path | None, out: Path = OUT):
    """Write <stem>_voice.mp3 (polished voice) and, with a bed, <stem>_mix.mp3 (voice over ducked music)."""
    polished = out / f"{stem}.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-af",
                    f"{POLISH},loudnorm=I=-16:TP=-1.5", "-ar", "48000", str(polished)], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(polished), "-b:a", "160k",
                    str(out / f"{stem}_voice.mp3")], check=True)
    if bed:
        total = duration(polished) + 1.2 + 2.5      # 1.2 s of music before the first word, 2.5 s after the last
        gain = MUSIC_LUFS - _lufs(bed)              # music sits about 18 dB under the voice, then dips as it speaks
        graph = ("[0:a]aformat=channel_layouts=stereo,adelay=1200|1200,"
                 f"apad=whole_dur={total:.2f},asplit=2[v][key];"
                 f"[1:a]volume={gain:.1f}dB,aresample=48000,aformat=channel_layouts=stereo,"
                 f"afade=t=in:d=1.5,afade=t=out:st={total - 2.5:.2f}:d=2.5[m0];"
                 f"[m0][key]sidechaincompress={DUCK}[m];"
                 "[v][m]amix=inputs=2:duration=first:normalize=0[a]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(polished), "-stream_loop", "-1",
                        "-t", f"{total:.2f}", "-i", str(bed), "-filter_complex", graph, "-map", "[a]",
                        "-b:a", "160k", str(out / f"{stem}_mix.mp3")], check=True)
    polished.unlink()


def main():
    text = Path("explained/voice_sample.txt").read_text(encoding="utf-8").strip()
    key = os.environ.get("GEMINI_API_KEY_YT", "")
    if not key:
        sys.exit("[voices] GEMINI_API_KEY_YT is not set")
    OUT.mkdir(parents=True, exist_ok=True)
    bed = OUT / "bed.mp3"
    bed = bed if music_bed(bed) else None
    made = 0
    for i, voice in enumerate(VOICES):
        stem, wav = f"{'ABCDEFGH'[i]}_{voice}", OUT / f"{voice}.wav"
        model = gemini(text, voice, key, wav)
        if model:
            export(wav, stem, bed)
            wav.unlink()
        print(f"[voices] {stem}: {'ok via ' + model if model else 'failed'}")
        made += bool(model)
    if bed:
        bed.unlink()
    sys.exit(0 if made else 1)


if __name__ == "__main__":
    main()
