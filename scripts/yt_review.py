"""Review pack for a rendered long-form video: the "eyes and ears" every render goes through.

  python scripts/yt_review.py video.mp4 out/review --label "first cut" --words 884 --voice-seconds 475.6

Writes to the output folder (published to the `review` branch by the yt-review workflow):
  preview.mp4      480p, 15 fps, "DRAFT" watermark (small enough to share and to send for a second opinion)
  grid_NN.jpg      contact sheets: one frame every 2 s, with timestamps
  shots_NN.jpg     contact sheets: start, middle and end frame of every shot
  metrics.json     shot lengths, motion score, brightness, near-black time, frozen stretches, loudness,
                   pauses, words a minute, and which targets fail
  gemini.json      a second opinion from a Gemini Flash model on the preview (voice, picture/sentence
                   mismatch, unreadable text, boring parts), with timestamps
  REVIEW.md        the numbers and findings in one page

The Gemini step uses only GEMINI_API_KEY_YT and sends only the preview video (and the script text when
given). The key goes in a request header and is never printed. Gemini's answer is an opinion to check
against the frames, not a verdict.
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
GW, GH = 64, 36                       # motion/brightness are measured on 64x36 greyscale frames, 0.5 s apart
API = "https://generativelanguage.googleapis.com"
TARGETS = {"avg_shot_s": (3.0, 5.0), "max_shot_s": 7.0, "motion_score": 6.0, "wpm": (125, 135),
           "loudness_lufs": (-16.5, -13.5), "true_peak_db": -1.0, "near_black_share": 0.02}


def run(cmd: list[str], timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).stdout
    return float(out.decode().strip())


def clock(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


# ---------- preview and contact sheets ----------

def make_preview(video: Path, out: Path):
    vf = ("scale=-2:480,"
          f"drawtext=fontfile={FONT}:text='DRAFT':fontsize=30:fontcolor=white@0.55:"
          "box=1:boxcolor=black@0.35:boxborderw=6:x=(w-tw)/2:y=10")
    r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf", vf, "-r", "15", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "31", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-ac", "1",
             "-movflags", "+faststart", str(out)])
    if r.returncode != 0:
        sys.exit(f"[review] preview failed: {r.stderr.decode()[-400:]}")


def grid_sheets(preview: Path, outdir: Path) -> int:
    vf = ("fps=1/2,scale=384:216,"
          f"drawtext=fontfile={FONT}:text='%{{pts\\:hms}}':x=6:y=24:fontsize=20:fontcolor=yellow:"
          "box=1:boxcolor=black@0.7:boxborderw=4,tile=5x6")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(preview), "-vf", vf, "-q:v", "5",
         str(outdir / "grid_%02d.jpg")])
    return len(list(outdir.glob("grid_*.jpg")))


def find_cuts(preview: Path, total: float, threshold: float = 0.30, min_gap: float = 0.7) -> list[float]:
    """Hard picture changes (scene detection). Returns shot start times, beginning with 0."""
    err = run(["ffmpeg", "-hide_banner", "-i", str(preview), "-vf", f"select='gt(scene,{threshold})',showinfo",
               "-an", "-f", "null", "-"]).stderr.decode(errors="replace")
    cuts = [0.0]
    for m in re.finditer(r"pts_time:([\d.]+)", err):
        t = float(m.group(1))
        if t - cuts[-1] >= min_gap and total - t > 0.3:
            cuts.append(t)
    return cuts


def shot_sheets(preview: Path, shots: list[tuple[float, float]], outdir: Path, work: Path) -> int:
    per, fw, fh, label_w = 8, 320, 180, 170
    font = ImageFont.truetype(FONT, 20)
    sheets = 0
    for s0 in range(0, len(shots), per):
        rows = shots[s0:s0 + per]
        sheet = Image.new("RGB", (label_w + 3 * fw, fh * len(rows)), (20, 20, 24))
        d = ImageDraw.Draw(sheet)
        for r, (a, b) in enumerate(rows):
            n = s0 + r + 1
            d.text((8, r * fh + 50), f"#{n}\n{clock(a)}-{clock(b)}\n{b - a:.1f} s", font=font, fill=(255, 220, 90))
            for c, t in enumerate((a + min(0.15, (b - a) / 4), (a + b) / 2, b - min(0.2, (b - a) / 4))):
                f = work / "f.jpg"
                run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(preview), "-frames:v", "1",
                     "-vf", f"scale={fw}:{fh}", "-q:v", "5", str(f)])
                if f.exists():
                    sheet.paste(Image.open(f), (label_w + c * fw, r * fh))
                    f.unlink()
        sheets += 1
        sheet.save(outdir / f"shots_{sheets:02d}.jpg", quality=80)
    return sheets


# ---------- measurements ----------

def grey_frames(video: Path) -> list[bytes]:
    raw = run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf", f"fps=2,scale={GW}:{GH},format=gray",
               "-f", "rawvideo", "-"]).stdout
    n = GW * GH
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def motion_and_light(frames: list[bytes]) -> dict:
    n = GW * GH
    diffs = [sum(abs(x - y) for x, y in zip(a, b)) / n for a, b in zip(frames, frames[1:])]
    light = [sum(f) / n for f in frames]
    frozen, start = [], None
    for i, dv in enumerate(diffs + [99.0]):
        if dv < 0.05 and start is None:
            start = i
        elif dv >= 0.05 and start is not None:
            if (i - start) * 0.5 >= 2.0:
                frozen.append({"at": clock(start * 0.5), "seconds": round((i - start) * 0.5, 1)})
            start = None
    per_min = [round(statistics.median(diffs[i:i + 120]), 2) for i in range(0, len(diffs), 120) if diffs[i:i + 120]]
    return {"motion_score": round(statistics.median(diffs), 2) if diffs else 0.0,
            "motion_by_minute": per_min,
            "brightness_mean": round(statistics.mean(light), 1) if light else 0.0,
            "near_black_share": round(sum(1 for v in light if v < 16) / max(len(light), 1), 3),
            "frozen": frozen}


def loudness(video: Path) -> dict:
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af", "ebur128=peak=true", "-vn",
               "-f", "null", "-"]).stderr.decode(errors="replace")
    tail = err[err.rfind("Summary:"):]
    pick = lambda pat: (float(m.group(1)) if (m := re.search(pat, tail)) else None)   # noqa: E731
    return {"loudness_lufs": pick(r"I:\s+(-?[\d.]+) LUFS"), "loudness_range": pick(r"LRA:\s+(-?[\d.]+) LU"),
            "true_peak_db": pick(r"Peak:\s+(-?[\d.]+) dBFS")}


def pauses(video: Path) -> dict:
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af", "silencedetect=noise=-30dB:d=0.7",
               "-vn", "-f", "null", "-"]).stderr.decode(errors="replace")
    d = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", err)]
    return {"pauses_over_0_7s": len(d), "longest_pause_s": round(max(d), 2) if d else 0.0}


def judge(m: dict) -> list[str]:
    """Plain-language list of targets this render misses."""
    fails = []
    lo, hi = TARGETS["avg_shot_s"]
    if not lo <= m["avg_shot_s"] <= hi:
        fails.append(f"average shot {m['avg_shot_s']} s (target {lo:g}-{hi:g})")
    if m["max_shot_s"] > TARGETS["max_shot_s"]:
        fails.append(f"longest shot {m['max_shot_s']} s at {m['longest_shot_at']} (target {TARGETS['max_shot_s']:g})")
    if m["motion_score"] < TARGETS["motion_score"]:
        fails.append(f"motion score {m['motion_score']} (target {TARGETS['motion_score']:g} or more)")
    if m.get("wpm") is not None and not TARGETS["wpm"][0] <= m["wpm"] <= TARGETS["wpm"][1]:
        fails.append(f"speaking speed {m['wpm']} words a minute (target 125-135)")
    if m["loudness_lufs"] is not None and not TARGETS["loudness_lufs"][0] <= m["loudness_lufs"] <= TARGETS["loudness_lufs"][1]:
        fails.append(f"loudness {m['loudness_lufs']} LUFS (target -16 to -14)")
    if m["true_peak_db"] is not None and m["true_peak_db"] > TARGETS["true_peak_db"]:
        fails.append(f"peak {m['true_peak_db']} dB (target below -1)")
    if m["near_black_share"] > TARGETS["near_black_share"]:
        fails.append(f"{m['near_black_share']:.0%} of the time is near black")
    if m["frozen"]:
        fails.append(f"{len(m['frozen'])} frozen stretch(es) of 2 s or more")
    return fails


# ---------- second opinion ----------

PROMPT = """You are a strict video editor reviewing a DRAFT of a Nepali-language YouTube explainer.
Watch the whole video and listen to the narration. Report problems only; do not praise.
For EVERY moment where the picture does not show what the narrator is saying at that moment, add an issue
and say concretely what is on screen (for example: an animal, a ship, a flag and of which country, a
foreign city) and what is being said.
Also report: mispronounced or garbled Nepali words or names, parts where the voice sounds robotic or
unnatural, on-screen text that is unreadable or cut off, and stretches that are boring (nothing changes).
Answer with JSON only, in this shape:
{"summary": "two sentences",
 "scores": {"picture_match": 1-5, "voice_naturalness": 1-5, "pace": 1-5, "visual_quality": 1-5},
 "issues": [{"start": "m:ss", "end": "m:ss",
             "type": "picture_mismatch|pronunciation|robotic_voice|unreadable_text|boring|other",
             "said": "what the narrator says (short, English)", "shown": "what is on screen",
             "problem": "one sentence", "severity": 1-3}]}
"""


def _pick_models(key: str) -> list[str]:
    r = requests.get(f"{API}/v1beta/models", headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
    if r.status_code != 200:
        print(f"[review] model list: HTTP {r.status_code}")
        return []
    names = []
    for m in r.json().get("models", []):
        n = m.get("name", "").split("/")[-1]
        if "generateContent" not in m.get("supportedGenerationMethods", []) or "flash" not in n:
            continue
        if re.search(r"tts|image|live|audio|embed|lite|8b|thinking|exp", n):
            continue
        ver = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        names.append((float(ver.group(1)) if ver else 0.0, "preview" not in n, -len(n), n))
    return [n for *_, n in sorted(names, reverse=True)]


def gemini_review(preview: Path, script: str, key: str) -> dict:
    head = {"x-goog-api-key": key}
    size = preview.stat().st_size
    r = requests.post(f"{API}/upload/v1beta/files", timeout=60, json={"file": {"display_name": "draft preview"}},
                      headers={**head, "X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
                               "X-Goog-Upload-Header-Content-Length": str(size),
                               "X-Goog-Upload-Header-Content-Type": "video/mp4"})
    url = r.headers.get("X-Goog-Upload-URL")
    if r.status_code != 200 or not url:
        return {"error": f"upload start: HTTP {r.status_code}"}
    r = requests.post(url, timeout=600, data=preview.read_bytes(),
                      headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"})
    if r.status_code != 200:
        return {"error": f"upload: HTTP {r.status_code}"}
    info = r.json()["file"]
    try:
        for _ in range(60):
            if info.get("state") == "ACTIVE":
                break
            time.sleep(5)
            info = requests.get(f"{API}/v1beta/{info['name']}", headers=head, timeout=30).json()
        if info.get("state") != "ACTIVE":
            return {"error": f"file never became ready (state {info.get('state')})"}
        text = PROMPT + (f"\nThe script the narrator should be reading:\n{script}\n" if script else "")
        body = {"contents": [{"parts": [{"file_data": {"mime_type": "video/mp4", "file_uri": info["uri"]}},
                                        {"text": text}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
        tried = []
        for model in _pick_models(key)[:4]:
            r = requests.post(f"{API}/v1beta/models/{model}:generateContent", headers=head, json=body, timeout=600)
            tried.append(f"{model}: HTTP {r.status_code}")
            print(f"[review] gemini {tried[-1]}")
            if r.status_code != 200:
                continue
            try:
                raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                return {"model": model, **json.loads(raw)}
            except (KeyError, IndexError, ValueError) as e:
                tried.append(f"{model}: unreadable answer ({type(e).__name__})")
        return {"error": "no model answered", "tried": tried}
    finally:
        requests.delete(f"{API}/v1beta/{info['name']}", headers=head, timeout=30)


# ---------- report ----------

def write_report(out: Path, label: str, m: dict, fails: list[str], g: dict, sheets: tuple[int, int]):
    lines = [f"# Review: {label}", "", "DRAFT. Not published. Numbers are measured from the rendered file.", "",
             "## Numbers", "",
             f"- Length: {clock(m['length_s'])}",
             f"- Shots: {m['shots']} (average {m['avg_shot_s']} s, median {m['median_shot_s']} s, "
             f"longest {m['max_shot_s']} s at {m['longest_shot_at']})",
             f"- Shots over 7 s: {m['shots_over_7s']}",
             f"- Motion score: {m['motion_score']} (by minute: {m['motion_by_minute']})",
             f"- Brightness: {m['brightness_mean']} of 255; near black {m['near_black_share']:.1%} of the time",
             f"- Frozen stretches (2 s or more): {m['frozen'] or 'none'}",
             f"- Loudness: {m['loudness_lufs']} LUFS, peak {m['true_peak_db']} dB, range {m['loudness_range']} LU",
             f"- Pauses over 0.7 s: {m['pauses_over_0_7s']} (longest {m['longest_pause_s']} s)",
             f"- Speaking speed: {m.get('wpm', 'not given')} words a minute", "",
             "## Targets missed", ""] + ([f"- {f}" for f in fails] or ["- none"])
    lines += ["", "## Second opinion (Gemini; check each claim against the frames)", ""]
    if "error" in g:
        lines.append(f"- not available: {g['error']} {g.get('tried', '')}")
    else:
        lines += [f"- Model: {g.get('model')}", f"- Summary: {g.get('summary')}", f"- Scores: {g.get('scores')}", ""]
        for i in g.get("issues", []):
            lines.append(f"- {i.get('start')}-{i.get('end')} [{i.get('type')}, severity {i.get('severity')}] "
                         f"said: {i.get('said')} | shown: {i.get('shown')} | {i.get('problem')}")
    lines += ["", "## Files", "", f"- grid_01..{sheets[0]:02d}.jpg: one frame every 2 s",
              f"- shots_01..{sheets[1]:02d}.jpg: start, middle and end of every shot", "- preview.mp4: 480p draft"]
    (out / "REVIEW.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("out")
    ap.add_argument("--label", default="render")
    ap.add_argument("--words", type=int, default=0, help="spoken words in the script")
    ap.add_argument("--voice-seconds", type=float, default=0.0, help="length of the narration alone")
    ap.add_argument("--script", default="", help="text file with the narration, for the second opinion")
    ap.add_argument("--no-gemini", action="store_true")
    args = ap.parse_args()

    video, out = Path(args.video), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    work = out.parent / "review_work"
    work.mkdir(parents=True, exist_ok=True)
    total = duration(video)

    preview = out / "preview.mp4"
    make_preview(video, preview)
    grids = grid_sheets(preview, out)
    cuts = find_cuts(preview, total)
    shots = list(zip(cuts, cuts[1:] + [total]))
    sheets = shot_sheets(preview, shots, out, work)
    lens = [b - a for a, b in shots]
    longest = max(range(len(lens)), key=lens.__getitem__)

    m = {"label": args.label, "length_s": round(total, 1), "shots": len(shots),
         "avg_shot_s": round(statistics.mean(lens), 1), "median_shot_s": round(statistics.median(lens), 1),
         "max_shot_s": round(lens[longest], 1), "longest_shot_at": clock(shots[longest][0]),
         "shots_over_7s": sum(1 for v in lens if v > 7),
         "shot_starts": [round(c, 2) for c in cuts]}
    m.update(motion_and_light(grey_frames(video)))
    m.update(loudness(video))
    m.update(pauses(video))
    if args.words and args.voice_seconds:
        m["wpm"] = round(args.words / args.voice_seconds * 60)
    fails = judge(m)
    m["targets_missed"] = fails
    (out / "metrics.json").write_text(json.dumps(m, indent=1), encoding="utf-8")

    key = os.environ.get("GEMINI_API_KEY_YT", "")
    if args.no_gemini or not key:
        g = {"error": "skipped (no GEMINI_API_KEY_YT or --no-gemini)"}
    else:
        script = Path(args.script).read_text(encoding="utf-8") if args.script else ""
        try:
            g = gemini_review(preview, script, key)
        except requests.RequestException as e:
            g = {"error": f"request failed ({type(e).__name__})"}
    (out / "gemini.json").write_text(json.dumps(g, indent=1, ensure_ascii=False), encoding="utf-8")
    write_report(out, args.label, m, fails, g, (grids, sheets))
    print(f"[review] {args.label}: {len(shots)} shots, avg {m['avg_shot_s']} s, motion {m['motion_score']}, "
          f"{len(fails)} target(s) missed, gemini {'ok' if 'error' not in g else g['error']}")


if __name__ == "__main__":
    main()
