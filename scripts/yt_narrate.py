"""Record the full narration for one long-form video with the channel's narrator.

Takes a script in explained/ (Markdown: headings, [on-screen cues] and a Sources list are skipped; every
other line with Nepali text is spoken), voices it in ONE request with the chosen narrator and style, and
writes to out/narration/: narration_voice.mp3 (polished voice) and narration_mix.mp3 (with the quiet
music bed). Prints the real length, which sets the "N minutes" number in the title and thumbnail.
Uses only GEMINI_API_KEY_YT (the channel's own project), never the Reels' key; the key is never printed.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yt_voice_samples as vs   # noqa: E402  (same request, polish and mix as the chosen sample)
from longform import plan       # noqa: E402  (same reading of the script as the video maker)

NARRATOR = "Alnilam"
STYLE = ("A confident Nepali man with a deep, warm, resonant voice telling a true story on YouTube, straight to "
         "the viewer. Brisk and lively: about 130 words a minute, one sentence flowing into the next with only "
         "short breaths. Pause briefly only before big numbers and questions. Everyday spoken Nepali, not a news "
         "bulletin; clear emphasis on names and numbers. Sound like a real person, never robotic.")
OUT = Path("out/narration")


def spoken_text(script: str) -> str:
    """What the narrator reads: every shot line of the script, without picture notes or on-screen words."""
    return plan.spoken(plan.parse(script))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script", help="script file in explained/")
    args = ap.parse_args()
    key = os.environ.get("GEMINI_API_KEY_YT", "")
    if not key:
        sys.exit("[narrate] GEMINI_API_KEY_YT is not set")
    text = spoken_text(Path(args.script).read_text(encoding="utf-8"))
    print(f"[narrate] {len(text.split())} words, {len(text)} characters")
    OUT.mkdir(parents=True, exist_ok=True)
    wav = OUT / "raw.wav"
    model = vs.gemini(text, NARRATOR, key, wav, timeout=600, style=STYLE)
    if not model:
        sys.exit("[narrate] no audio (quota or request error, see above)")
    bed = OUT / "bed.mp3"
    bed = bed if vs.music_bed(bed) else None
    vs.export(wav, "narration", bed, out=OUT)
    secs = vs.duration(OUT / "narration_voice.mp3")
    print(f"[narrate] ok via {model}: {secs:.0f} s = {int(secs // 60)}:{int(secs % 60):02d} "
          f"(title number: {round(secs / 60 * 2) / 2:g} minutes)")
    wav.unlink()
    if bed:
        bed.unlink()


if __name__ == "__main__":
    main()
