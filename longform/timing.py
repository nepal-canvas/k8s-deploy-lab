"""When each paragraph and subtitle line is spoken, from one narration file (no word timings needed).

Start from the share of characters (the narrator reads at an even pace), then snap every boundary to the
nearest real pause in the audio (ffmpeg silencedetect), so scenes change exactly between sentences.
"""
import re
import subprocess
from pathlib import Path

SIL = re.compile(r"silence_(start|end): (-?[\d.]+)")


def pauses(audio: Path, min_len: float, noise_db: int = -35) -> list[float]:
    """Middle of every pause at least `min_len` seconds long."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(audio), "-af",
                          f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=300).stderr
    out, start = [], None
    for kind, val in SIL.findall(err):
        if kind == "start":
            start = float(val)
        elif start is not None:
            out.append((start + float(val)) / 2)
            start = None
    return out


def snap(estimates: list[float], marks: list[float], window: float, floor: float = 0.0) -> list[float]:
    """Move each estimate to the nearest mark within `window` s, keeping the list increasing."""
    out, last = [], floor
    for e in estimates:
        near = [m for m in marks if abs(m - e) <= window and m > last + 0.5]
        t = min(near, key=lambda m: abs(m - e)) if near else max(e, last + 0.5)
        out.append(t)
        last = t
    return out


def split(lengths: list[int], start: float, end: float, marks: list[float], window: float) -> list[float]:
    """Boundaries between consecutive pieces of text (len(lengths) - 1 of them) inside [start, end]."""
    total = sum(lengths) or 1
    est, acc = [], 0
    for n in lengths[:-1]:
        acc += n
        est.append(start + (end - start) * acc / total)
    inside = [m for m in marks if start < m < end]
    return snap(est, inside, window, floor=start)


def spans(bounds: list[float], start: float, end: float) -> list[tuple[float, float]]:
    edges = [start] + bounds + [end]
    return list(zip(edges[:-1], edges[1:]))
