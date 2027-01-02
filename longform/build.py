"""Build one long-form video: script + recorded narration -> 1920x1080 MP4 with music, footage and graphics.

  python -m longform.build explained/ncell_ntc_script.md narration_voice.mp3 out/longform/video.mp4 \
      --plan explained/ncell_ntc_plan.json

Each spoken paragraph becomes one scene. Its background is a Pixabay clip (dimmed, slow push-in) or, when the
script asks for it, a full-screen graphic (Nepal map, world map, bar chart). On top: the script's on-screen
words, chapter card, name cards, corner marks and Nepali subtitles, drawn per frame (graphics.py) and encoded
with alpha. Scenes are joined without re-encoding, then the narration and a ducked music bed are added.
Nothing here calls Gemini: the voice was recorded once by scripts/yt_narrate.py.
"""
import argparse
import json
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image

from pipeline import visuals
from pipeline.motion import _encode
from pipeline.render import DUCK, MUSIC, _lufs

from . import graphics as g
from . import plan, timing

LEAD = 1.2        # music before the first word (same as the narration mix)
TAIL = 1.5        # after the last word, before the end card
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
    """Horizontal Pixabay clips per chapter, each used once; None when nothing can be had."""

    def __init__(self, keywords: dict[str, list[str]], workdir: Path):
        self.keywords, self.workdir, self.pool, self.used = keywords, workdir, {}, set()

    def _fill(self, chapter: int):
        clips = []
        for kw in self.keywords.get(str(chapter), []) + self.keywords.get("any", []):
            for kind, url, _ in visuals.pixabay(kw, 3, "videos", orientation="horizontal", size="large"):
                if url in self.used:
                    continue
                self.used.add(url)
                p = self.workdir / f"clip{len(self.used)}.mp4"
                try:
                    visuals.download(url, p)
                    clips.append(p)
                except Exception as e:
                    print(f"[footage] download failed ({type(e).__name__})")
        random.shuffle(clips)
        self.pool[chapter] = clips

    def next(self, chapter: int) -> Path | None:
        if chapter not in self.pool:
            self._fill(chapter)
        return self.pool[chapter].pop() if self.pool[chapter] else None


def overlay_clip(p: plan.Paragraph, first_in_chapter: bool, subs: list[tuple[float, float, str]],
                 frames: int, out: Path, lead_in: float = 0.0):
    """Transparent layer for one scene: chrome, chapter card, cues, subtitles, purple tint."""
    dur = frames / g.FPS
    card = first_in_chapter and p.chapter > 1
    windows = g.cue_windows(p, dur - lead_in, (g.CARD if card else 0.3))
    windows = [(c, s + lead_in, d) for c, s, d in windows]
    top = p.scene is not None
    state = {"key": None}

    def frame(t: float):
        sub = next((s for a, b, s in subs if a <= t < b), "")
        live = [(c, t - s, d) for c, s, d in windows if s <= t < s + d]
        moving = any(g.animating(c, lt, d) for c, lt, d in live)
        in_card = card and t < g.CARD + lead_in and t >= lead_in
        key = [sub, tuple((c.text, round(lt, 2) if moving else 0) for c, lt, d in live), in_card,
                round(t, 2) if (in_card and (t - lead_in < 0.4 or t - lead_in > g.CARD - 0.4)) else 0]
        if key == state["key"]:
            return None
        state["key"] = key
        canvas = Image.new("RGBA", (g.W, g.H), (0, 0, 0, 0))
        if p.tint:
            canvas.alpha_composite(Image.new("RGBA", (g.W, g.H), g.PURPLE + (85,)))
        canvas.alpha_composite(g.chrome_layer(p.chapter, p.title))
        for c, lt, d in live:
            g.draw_cue(canvas, c, lt, d, top)
        if in_card:
            ct = t - lead_in
            a = min(1.0, ct / 0.3, (g.CARD - ct) / 0.3)
            layer = g.chapter_card(p.chapter, p.title)
            if a < 1:
                layer = layer.copy()
                layer.putalpha(layer.getchannel("A").point(lambda v: int(v * a)))
            canvas.alpha_composite(layer)
        if sub:
            s = g.subtitle_layer(sub)
            canvas.alpha_composite(s, ((g.W - s.width) // 2, g.H - s.height - 40))
        return canvas

    _encode(frame, out, (g.W, g.H), frames, alpha=True)


def graphic_clip(cue: plan.Cue, frames: int, out: Path):
    def frame(t: float):
        if cue.kind == "world":
            return g.world_frame(cue.data["countries"], t)
        if cue.kind == "nepal":
            return g.nepal_frame(t)
        return g.chart_frame(cue.data["a"], cue.data["b"], t)
    _encode(frame, out, (g.W, g.H), frames)


def scene(base: Path | None, is_video: bool, over: Path, frames: int, out: Path):
    dur = frames / g.FPS
    if base is None:                         # plain navy background
        src = ["-loop", "1", "-framerate", str(g.FPS), "-t", f"{dur:.3f}", "-i", str(out.with_suffix(".png"))]
        g.navy_background().save(out.with_suffix(".png"))
        bg = "[0:v]format=yuv420p[bg]"
    elif is_video:
        src = ["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", str(base)]
        bg = (f"[0:v]fps={g.FPS},scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
              f"scale=w='trunc(1920*(1+0.06*t/{dur:.2f})/2)*2':h=-2:eval=frame,crop=1920:1080,"
              "eq=brightness=-0.10:saturation=0.85,vignette=PI/4,format=yuv420p[bg]")
    else:                                    # a full-screen graphic, already 1920x1080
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
             f"afade=t=in:d=1.5,afade=t=out:st={total - 3:.2f}:d=3[m0];"
             f"[m0][key]sidechaincompress={DUCK}[m];[v][m]amix=inputs=2:duration=first:normalize=0[a]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice), "-stream_loop", "-1", "-t", f"{total:.2f}",
         "-i", str(bed), "-filter_complex", graph, "-map", "[a]", "-ar", "48000", str(out)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("voice")
    ap.add_argument("out")
    ap.add_argument("--plan", help="JSON with footage keywords per chapter")
    ap.add_argument("--only", type=int, default=0, help="render only the first N scenes (preview)")
    args = ap.parse_args()

    paras = plan.parse(Path(args.script).read_text(encoding="utf-8"))
    keywords = json.loads(Path(args.plan).read_text())["footage"] if args.plan else {}
    voice = Path(args.voice)
    vlen = duration(voice)
    work = Path(args.out).parent / "work"
    work.mkdir(parents=True, exist_ok=True)

    # timing: paragraph boundaries snap to long pauses, subtitle lines to any pause
    long_p, short_p = timing.pauses(voice, 0.45), timing.pauses(voice, 0.2)
    bounds = timing.split([len(p.text) for p in paras], 0.0, vlen, long_p, 3.0)
    spans = timing.spans(bounds, 0.0, vlen)
    print(f"[longform] {len(paras)} scenes, voice {vlen:.1f} s, {len(long_p)} long pauses")

    # frame-exact scene lengths on the final timeline (lead-in belongs to scene 1, tail to the last)
    edges = [0.0] + [LEAD + b for b in bounds] + [LEAD + vlen + TAIL]
    fr = [round(e * g.FPS) for e in edges]
    footage = Footage(keywords, work)
    n = args.only or len(paras)
    parts = []
    for i, p in enumerate(paras[:n]):
        frames = fr[i + 1] - fr[i]
        t0 = fr[i] / g.FPS
        lead_in = LEAD if i == 0 else 0.0
        sents = plan.sentences(p.text)
        a, b = spans[i]
        sb = timing.split([len(s) for s in sents], a, b, short_p, 1.2)
        subs = [(LEAD + x - t0, LEAD + y - t0, s) for (x, y), s in zip(timing.spans(sb, a, b), sents)]
        first = i == 0 or paras[i - 1].chapter != p.chapter
        over = work / f"o{i:02d}.mov"
        overlay_clip(p, first, subs, frames, over, lead_in)
        if p.scene:
            base = work / f"g{i:02d}.mp4"
            graphic_clip(p.scene, frames, base)
            is_video = False
        else:
            base, is_video = footage.next(p.chapter), True
        out = work / f"s{i:02d}.mp4"
        scene(base, is_video, over, frames, out)
        over.unlink()
        parts.append(out)
        print(f"[longform] scene {i + 1}/{n}: {frames / g.FPS:.1f} s, "
              f"{'graphic' if p.scene else 'footage' if base else 'plain'}")

    end = work / "end.mp4"
    end_png = work / "end.png"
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


if __name__ == "__main__":
    sys.exit(main())
