"""Build one long-form video: script + recorded narration -> 1920x1080 MP4 with music, pictures and graphics.

  python -m longform.build explained/ncell_ntc_script.md narration_voice.mp3 out/longform/video.mp4

Each spoken line of the script is one shot (3-5 s). Its picture is what the script names for it: an
animation drawn per frame (anims.py), or a real Pixabay clip only when the clip's own tags contain the
words asked for (no random clips; otherwise the named animation). On top: big on-screen words held until
the shot's sentence ends, name cards, chapter cards, corner marks and Nepali subtitles, encoded with alpha.
Shots are joined without re-encoding, then the narration and a ducked music bed are added.
Nothing here calls Gemini: the voice was recorded once by scripts/yt_narrate.py.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import requests
from PIL import Image

from pipeline import config, visuals
from pipeline.motion import _encode
from pipeline.render import DUCK, MUSIC, _lufs

from . import anims
from . import graphics as g
from . import plan, timing

LEAD = 1.0        # music before the first word
TAIL = 1.2        # after the last word, before the end card
END = 6.0         # end card (room for YouTube end-screen elements)
MUSIC_LUFS = -32
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(g.FPS)]


def run(cmd: list[str], timeout: int = 900):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-600:]}")


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


class Footage:
    """Real clips, but only exact ones: every word asked for must be among the clip's Pixabay tags."""

    def __init__(self, workdir: Path):
        self.workdir, self.used = workdir, set()

    def find(self, words: str) -> Path | None:
        if not words or not config.PIXABAY_API_KEY:
            return None
        need = [w.lower() for w in words.split()]
        try:
            r = requests.get("https://pixabay.com/api/videos/", timeout=20,
                             params={"key": config.PIXABAY_API_KEY, "q": words, "per_page": 50,
                                     "safesearch": "true", "orientation": "horizontal"})
            hits = r.json().get("hits", []) if r.status_code == 200 else []
        except Exception as e:
            print(f"[footage] search failed ({type(e).__name__})")
            return None
        for h in hits:
            tags = {t.strip().lower() for t in h.get("tags", "").split(",")}
            tag_words = {w for t in tags for w in t.split()}
            if not all(w in tag_words for w in need) or h["id"] in self.used:
                continue
            v = h["videos"].get("large") or h["videos"].get("medium")
            if not v or not v.get("url"):
                continue
            p = self.workdir / f"clip{h['id']}.mp4"
            try:
                visuals.download(v["url"], p)
            except Exception as e:
                print(f"[footage] download failed ({type(e).__name__})")
                continue
            self.used.add(h["id"])
            print(f"[footage] '{words}' -> pixabay {h['id']} tags: {h.get('tags', '')}")
            return p
        print(f"[footage] '{words}': no clip with matching tags, using the animation")
        return None


def overlay_clip(shot: plan.Shot, chapter_start: bool, subs: list[tuple[float, float, str]],
                 frames: int, out: Path, lead_in: float = 0.0):
    """Transparent layer for one shot: corner marks, chapter card, on-screen words, name card, subtitles."""
    dur = frames / g.FPS
    card = chapter_start and shot.chapter > 1
    start = lead_in + (g.CARD if card else 0.15)
    words = [c for c in shot.cues if c.kind != "name"][:1]
    names = [c for c in shot.cues if c.kind == "name"]
    state = {"key": None}

    def frame(t: float):
        lt = t - start
        live = lt >= 0 and lt < dur - start
        span = dur - start
        moving = live and any(g.animating(c, lt, span) for c in words + names)
        in_card = card and lead_in <= t < lead_in + g.CARD
        sub = next((s for a, b, s in subs if a <= t < b), "")
        edge = in_card and (t - lead_in < 0.35 or t - lead_in > g.CARD - 0.35)
        key = (sub, live, round(lt, 2) if moving else 0, in_card, round(t, 2) if edge else 0)
        if key == state["key"]:
            return None
        state["key"] = key
        canvas = Image.new("RGBA", (g.W, g.H), (0, 0, 0, 0))
        canvas.alpha_composite(g.chrome_layer(shot.chapter, shot.title))
        if live:
            for c in words + names:
                g.draw_cue(canvas, c, lt, span, True)
        if in_card:
            ct = t - lead_in
            a = min(1.0, ct / 0.3, (g.CARD - ct) / 0.3)
            layer = g.chapter_card(shot.chapter, shot.title)
            if a < 1:
                layer = layer.copy()
                layer.putalpha(layer.getchannel("A").point(lambda v: int(v * a)))
            canvas.alpha_composite(layer)
        if sub:
            s = g.subtitle_layer(sub)
            canvas.alpha_composite(s, ((g.W - s.width) // 2, g.H - s.height - 36))
        return canvas

    _encode(frame, out, (g.W, g.H), frames, alpha=True)


def picture_clip(shot: plan.Shot, frames: int, out: Path):
    dur = frames / g.FPS
    v = shot.visual
    _encode(lambda t: anims.frame(v.anim, t, dur, v.params), out, (g.W, g.H), frames)


def compose(base: Path, is_video: bool, over: Path, frames: int, out: Path):
    dur = frames / g.FPS
    if is_video:        # real clip: half the darkening of the first cut, slow push-in
        src = ["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", str(base)]
        bg = (f"[0:v]fps={g.FPS},scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
              f"scale=w='trunc(1920*(1+0.05*t/{dur:.2f})/2)*2':h=-2:eval=frame,crop=1920:1080,"
              "eq=brightness=-0.05:saturation=0.95,vignette=PI/6,format=yuv420p[bg]")
    else:
        src = ["-i", str(base)]
        bg = "[0:v]format=yuv420p[bg]"
    run(["ffmpeg", "-y", "-loglevel", "error"] + src + ["-i", str(over), "-filter_complex",
         f"{bg};[bg][1:v]overlay=0:0:shortest=1[v]", "-map", "[v]", "-frames:v", str(frames), "-an"]
        + ENC + [str(out)])


def mix_audio(voice: Path, total: float, workdir: Path, out: Path):
    bed = workdir / "bed.mp3"
    have_bed = False
    for url in MUSIC["calm"]:
        try:
            visuals.download(url, bed)
            have_bed = bed.stat().st_size > 100_000
        except Exception as e:
            print(f"[music] download failed ({type(e).__name__})")
        if have_bed:
            break
    lead_ms = int(LEAD * 1000)
    if not have_bed:
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice), "-af",
             f"adelay={lead_ms}|{lead_ms},apad=whole_dur={total:.2f}", "-ac", "2", "-ar", "48000", str(out)])
        return
    gain = MUSIC_LUFS - _lufs(bed)
    graph = (f"[0:a]aresample=48000,aformat=channel_layouts=stereo,adelay={lead_ms}|{lead_ms},"
             f"apad=whole_dur={total:.2f},asplit=2[v][key];"
             f"[1:a]volume={gain:.1f}dB,aresample=48000,aformat=channel_layouts=stereo,"
             f"afade=t=in:d=1.0,afade=t=out:st={total - 3:.2f}:d=3[m0];"
             f"[m0][key]sidechaincompress={DUCK}[m];[v][m]amix=inputs=2:duration=first:normalize=0[a]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice), "-stream_loop", "-1", "-t", f"{total:.2f}",
         "-i", str(bed), "-filter_complex", graph, "-map", "[a]", "-ar", "48000", str(out)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("voice")
    ap.add_argument("out")
    ap.add_argument("--only", type=int, default=0, help="render only the first N shots (preview)")
    args = ap.parse_args()

    shots = plan.parse(Path(args.script).read_text(encoding="utf-8"))
    voice = Path(args.voice)
    vlen = duration(voice)
    work = Path(args.out).parent / "work"
    work.mkdir(parents=True, exist_ok=True)

    # shot boundaries: share of characters, snapped to the nearest real pause between sentences
    pauses = timing.pauses(voice, 0.22)
    bounds = timing.split([len(s.text) for s in shots], 0.0, vlen, pauses, 1.5)
    spans = timing.spans(bounds, 0.0, vlen)
    print(f"[longform] {len(shots)} shots, voice {vlen:.1f} s ({len(shots) / max(vlen, 1) * 60:.0f} shots a minute)")

    edges = [0.0] + [LEAD + b for b in bounds] + [LEAD + vlen + TAIL]
    fr = [round(e * g.FPS) for e in edges]
    footage = Footage(work)
    n = args.only or len(shots)
    parts, chapters = [], []
    for i, s in enumerate(shots[:n]):
        frames = fr[i + 1] - fr[i]
        t0 = fr[i] / g.FPS
        lead_in = LEAD if i == 0 else 0.0
        sents = plan.sentences(s.text)
        a, b = spans[i]
        sb = timing.split([len(x) for x in sents], a, b, pauses, 0.8)
        subs = [(LEAD + x - t0, LEAD + y - t0, txt) for (x, y), txt in zip(timing.spans(sb, a, b), sents)]
        first = i == 0 or shots[i - 1].chapter != s.chapter
        if first:
            chapters.append((t0, s.chapter, s.title))
        over = work / f"o{i:03d}.mov"
        overlay_clip(s, first, subs, frames, over, lead_in)
        clip = footage.find(s.visual.footage)
        if clip:
            base, is_video, what = clip, True, f"footage {s.visual.footage}"
        else:
            base, is_video, what = work / f"p{i:03d}.mp4", False, f"anim {s.visual.anim}"
            picture_clip(s, frames, base)
        out = work / f"s{i:03d}.mp4"
        compose(base, is_video, over, frames, out)
        over.unlink()
        if not is_video:
            base.unlink()
        parts.append(out)
        print(f"[longform] shot {i + 1}/{n}: {frames / g.FPS:.1f} s, {what}")

    end, end_png = work / "end.mp4", work / "end.png"
    g.end_card().convert("RGB").save(end_png)
    run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(g.FPS), "-i", str(end_png),
         "-frames:v", str(round(END * g.FPS)), "-vf", "format=yuv420p"] + ENC + [str(end)])
    parts.append(end)

    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    video = work / "video.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)])
    total = duration(video)
    audio = work / "audio.wav"
    mix_audio(voice, total, work, audio)
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", args.out])
    secs = duration(Path(args.out))
    print(f"[longform] done: {args.out} {int(secs // 60)}:{int(secs % 60):02d}")
    print("[longform] chapters for the description:")
    for t0, ch, title in chapters:
        print(f"[longform]   {int(t0 // 60):02d}:{int(t0 % 60):02d} {ch}. {title}")


if __name__ == "__main__":
    sys.exit(main())
