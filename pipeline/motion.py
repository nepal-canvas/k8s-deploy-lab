"""Animated scenes, all free: frames are drawn with Pillow and piped to ffmpeg (no browser, no paid tool).

The idea comes from the code-rendered "motion graphics" Reels (Remotion / HyperFrames style): instead of a still
card, the screen keeps moving. Five pieces, all in the Page's colours (navy, crimson, white, yellow accent):
  number_clip      the key number counts up and pops in, its meaning slides in under it
  map_clip         district locator: the district fills red, a pin drops on it, rings pulse
  quote_clip       a named person's exact words appear word by word under a big quote mark
  keyword_overlay  one big word pops in over the scene's footage, then fades (transparent strip)
  hook_overlay     the headline appears word by word over the first shot (transparent)
Opaque clips are H.264 (W x H); overlays are QuickTime RLE with alpha, sized to the strip they cover.
"""
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import infocards, visuals

W, H, FPS = 1080, 1920, 30
BG = (14, 19, 34)
GRID = (255, 255, 255, 9)
RED = (220, 20, 60)
WHITE = (255, 255, 255)
SUB = (190, 198, 214)
YELLOW = (255, 210, 0)
LAND, EDGE = (52, 64, 92), (96, 110, 140)
DEV = str.maketrans("0123456789", "०१२३४५६७८९")
ASC = str.maketrans("०१२३४५६७८९", "0123456789")


# ---------- helpers ----------

def ease_out(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_back(x: float) -> float:
    """Overshoots a little, then settles: the 'pop'."""
    x = min(max(x, 0.0), 1.0)
    c = 1.70158
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def _phase(t: float, start: float, length: float) -> float:
    return min(max((t - start) / length, 0.0), 1.0)


def font(size: float, latin: bool = False):
    return _font(max(int(round(size)), 8), latin)


@lru_cache(maxsize=256)
def _font(size: int, latin: bool):
    return visuals._font(size, latin=latin)


@lru_cache(maxsize=1)
def background() -> Image.Image:
    """Dark navy with a faint grid and a soft crimson glow near the top: drawn once, reused by every clip."""
    im = Image.new("RGBA", (W, H), BG + (255,))
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(grid)
    for x in range(0, W, 72):
        d.line([(x, 0), (x, H)], fill=GRID, width=1)
    for y in range(0, H, 72):
        d.line([(0, y), (W, y)], fill=GRID, width=1)
    im.alpha_composite(grid)
    glow = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))   # wide blur at quarter size
    ImageDraw.Draw(glow).ellipse([W // 8 - 150, 60, W // 8 + 150, 300], fill=RED + (70,))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(40)).resize((W, H), Image.BILINEAR))
    ImageDraw.Draw(im).rectangle([0, 0, W, 14], fill=RED + (255,))
    return im


def _encode(frames, out: Path, size: tuple[int, int], n: int, alpha: bool = False) -> Path:
    """Pipe n frames (PIL images) to ffmpeg. Opaque: rgb24 -> H.264. Alpha: rgba -> QuickTime RLE."""
    w, h = size
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24",
           "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-"]
    cmd += (["-c:v", "qtrle"] if alpha else
            ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"])
    proc = subprocess.Popen(cmd + [str(out)], stdin=subprocess.PIPE)
    last, still = None, 0
    try:
        for i in range(n):
            im = frames(i / FPS)
            if im is None:          # the frame did not change: send the previous bytes again
                still += 1
            else:
                last = im.convert("RGBA" if alpha else "RGB").tobytes()
            proc.stdin.write(last)
        proc.stdin.close()
    except BrokenPipeError:
        pass
    if proc.wait(timeout=300) != 0:
        raise RuntimeError(f"ffmpeg failed for {out.name}")
    return out


def _center_text(d, y, text, f, fill, x_mid=W // 2):
    tw = d.textlength(text, font=f)
    d.text((x_mid - tw / 2, y), text, font=f, fill=fill)
    return tw


def _fit(text: str, size: int, max_w: int, latin: bool = False, floor: int = 60) -> int:
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    while size > floor and probe.textlength(text, font=font(size, latin)) > max_w:
        size -= 6
    return size


# ---------- number counter ----------

NUM = re.compile(r"[0-9०-९]+(?:[.,][0-9०-९]+)*")


def _counting(value: str, p: float) -> str:
    """The value with its first number at fraction p of the way from 0 (same digits, unit and decimals)."""
    m = NUM.search(value)
    if not m or p >= 1:
        return value
    raw = m.group(0)
    dev = any("०" <= ch <= "९" for ch in raw)
    plain = raw.translate(ASC).replace(",", "")
    try:
        target = float(plain)
    except ValueError:
        return value
    dec = len(plain.split(".")[1]) if "." in plain else 0
    cur = f"{target * p:.{dec}f}"
    if "," in raw:                              # keep thousands separators if the source had them
        whole, _, frac = cur.partition(".")
        whole = f"{int(whole):,}"
        cur = whole + ("." + frac if frac else "")
    if dev:
        cur = cur.translate(DEV)
    return value[:m.start()] + cur + value[m.end():]


def number_clip(value: str, label: str, out: Path, dur: float = 4.0, kicker: str = "संख्यामा") -> Path | None:
    """The key number counts up from 0 and pops in; a red bar grows; the meaning slides up under it."""
    if not value or not NUM.search(value):
        return None
    size = _fit(value, 300 if len(value) <= 4 else 230 if len(value) <= 7 else 170, W - 160)
    label_lines = visuals._wrap(ImageDraw.Draw(Image.new("RGB", (8, 8))), label or "", font(62), W - 180)[:3]
    y_num = 600

    def frame(t):
        if t > 1.6 and t - 1 / FPS > 1.6:
            return None
        im = background().copy()
        d = ImageDraw.Draw(im)
        a = int(255 * ease_out(_phase(t, 0.0, 0.3)))
        d.text((90, 250), kicker, font=font(50), fill=RED + (a,))
        s = 0.55 + 0.45 * ease_back(_phase(t, 0.05, 0.45))
        txt = _counting(value, ease_out(_phase(t, 0.05, 0.9)))
        f = font(size * s)
        tw = d.textlength(txt, font=f)
        y = y_num + size * (1 - s) / 2
        glow = Image.new("RGBA", (W // 2, 400), (0, 0, 0, 0))
        ImageDraw.Draw(glow).text((W // 4 - tw / 4, 40), txt, font=font(size * s / 2), fill=RED + (160,))
        im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(12)).resize((W, 800)), (0, int(y) - 80))
        d.text(((W - tw) / 2, y), txt, font=f, fill=WHITE)
        bw = 200 * ease_out(_phase(t, 0.35, 0.45))
        yb = y_num + size + 70
        d.rectangle([W / 2 - bw / 2, yb, W / 2 + bw / 2, yb + 12], fill=RED)
        p = ease_out(_phase(t, 0.55, 0.5))
        yy = yb + 70 + 40 * (1 - p)
        for ln in label_lines:
            _center_text(d, yy, ln, font(62), SUB + (int(255 * p),)); yy += 88
        return im

    return _encode(frame, out, (W, H), int(dur * FPS))


# ---------- map ----------

def map_clip(district_en: str, label_ne: str, sub_ne: str, out: Path, dur: float = 4.0) -> Path | None:
    """District locator: neighbours drawn, the district fills red, a pin drops on it and rings pulse."""
    lay = infocards.map_layout(district_en)
    if not lay:
        return None
    base = background().copy()
    d = ImageDraw.Draw(base)
    for k, ring in lay["near"]:
        d.polygon(ring, fill=LAND, outline=EDGE)
    target = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    td = ImageDraw.Draw(target)
    for k, ring in lay["near"]:
        if k == lay["target"]:
            td.polygon(ring, fill=RED + (255,), outline=WHITE + (255,))
    d.text((80, H - 120), "नक्सा: geoBoundaries (CC BY 4.0)", font=font(28), fill=(120, 130, 150))
    tx, ty = lay["pin"]
    name = label_ne or district_en

    def frame(t):
        im = base.copy()
        fill = ease_out(_phase(t, 0.15, 0.45))
        if fill > 0:
            layer = target.copy()
            layer.putalpha(target.getchannel("A").point(lambda v: int(v * fill)))
            im.alpha_composite(layer)
        d = ImageDraw.Draw(im)
        p = ease_out(_phase(t, 0.0, 0.4))
        d.text((80 - 60 * (1 - p), 175), "कहाँ?", font=font(46), fill=RED + (int(255 * p),))
        p2 = ease_out(_phase(t, 0.1, 0.45))
        d.text((80 - 90 * (1 - p2), 240), name, font=font(104), fill=WHITE + (int(255 * p2),))
        if sub_ne:
            d.text((80, 395), sub_ne, font=font(46), fill=SUB + (int(255 * ease_out(_phase(t, 0.35, 0.4))),))
        drop = ease_back(_phase(t, 0.5, 0.45))
        if t >= 0.5:
            py = ty - 260 * (1 - drop)
            for k in range(2):            # pulse rings every 1.2 s after the pin lands
                q = ((t - 1.0 - 0.6 * k) % 1.2) / 1.2 if t > 1.0 + 0.6 * k else -1
                if q >= 0:
                    r = 24 + 110 * q
                    d.ellipse([tx - r, ty - r, tx + r, ty + r], outline=WHITE + (int(200 * (1 - q)),), width=5)
            d.polygon([(tx, py + 6), (tx - 26, py - 44), (tx + 26, py - 44)], fill=WHITE)
            d.ellipse([tx - 34, py - 104, tx + 34, py - 36], fill=WHITE, outline=RED, width=8)
            d.ellipse([tx - 12, py - 82, tx + 12, py - 58], fill=RED)
        return im

    return _encode(frame, out, (W, H), int(dur * FPS))


# ---------- quote ----------

def quote_clip(text: str, who: str, out: Path, dur: float = 4.5) -> Path | None:
    """A named person's exact words: big quote mark, the words appear one by one, the name slides in."""
    text = (text or "").strip().strip('"“”\'')
    if not text or not who:
        return None
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    size = 84 if len(text) <= 45 else 72 if len(text) <= 70 else 62
    lines = visuals._wrap(probe, text, font(size), W - 200)[:5]
    words = [(li, w) for li, ln in enumerate(lines) for w in ln.split()]
    step = min(0.1, 1.1 / max(len(words), 1))   # all words in by ~1.5 s: a quote shot can be ~2 s long
    y0 = 640
    lh = int(size * 1.45)
    done = 0.35 + step * len(words) + 0.3

    def frame(t):
        if t > done + 0.5 and t - 1 / FPS > done + 0.5:
            return None
        im = background().copy()
        d = ImageDraw.Draw(im)
        s = ease_back(_phase(t, 0.0, 0.4))
        if s > 0:
            fq = font(360 * s, latin=True)
            d.text((80, 300 - 120 * s), "“", font=fq, fill=RED + (int(255 * min(s, 1)),))
        x = {li: 100 for li in range(len(lines))}
        sp = probe.textlength(" ", font=font(size))
        for k, (li, w) in enumerate(words):
            p = ease_out(_phase(t, 0.35 + step * k, 0.18))
            ww = probe.textlength(w, font=font(size))
            if p > 0:
                d.text((x[li], y0 + li * lh + 22 * (1 - p)), w, font=font(size), fill=WHITE + (int(255 * p),))
            x[li] += ww + sp
        p = ease_out(_phase(t, done - 0.2, 0.4))
        if p > 0:
            fw = font(52)
            nw = d.textlength(who, font=fw)
            yy = y0 + len(lines) * lh + 60
            xx = 100 - 80 * (1 - p)
            d.rounded_rectangle([xx, yy, xx + nw + 90, yy + 84], radius=42, fill=RED + (int(255 * p),))
            d.text((xx + 45, yy + 10), who, font=fw, fill=WHITE + (int(255 * p),))
        return im

    return _encode(frame, out, (W, H), int(dur * FPS))


# ---------- overlays ----------

KW_H, KW_Y = 420, 600          # strip for the keyword pop, kept clear of the subtitles and the headline


def keyword_overlay(word: str, out: Path, dur: float = 1.6) -> tuple[Path, int] | None:
    """One big word pops in over the footage (crimson pill, white text, soft glow), holds, fades.
    Returns (path, y) of a W x KW_H transparent strip to overlay at y."""
    word = (word or "").strip()
    if not word or len(word) > 24:
        return None
    size = _fit(word, 120, W - 260, floor=64)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    tw = probe.textlength(word, font=font(size))
    pill = Image.new("RGBA", (int(tw) + 140, int(size * 1.6)), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pill)
    pd.rounded_rectangle([0, 0, pill.width - 1, pill.height - 1], radius=28, fill=RED + (245,))
    pd.text((70, int(size * 0.22)), word, font=font(size), fill=WHITE)
    glow = Image.new("RGBA", (pill.width + 120, pill.height + 120), (0, 0, 0, 0))
    glow.alpha_composite(pill, (60, 60))
    glow = glow.filter(ImageFilter.GaussianBlur(28))

    def frame(t):
        s = 0.4 + 0.6 * ease_back(_phase(t, 0.0, 0.35))
        fade = 1 - _phase(t, dur - 0.3, 0.3)
        im = Image.new("RGBA", (W, KW_H), (0, 0, 0, 0))
        if fade <= 0:
            return im
        g = glow.resize((max(int(glow.width * s), 1), max(int(glow.height * s), 1)), Image.BILINEAR)
        p = pill.resize((max(int(pill.width * s), 1), max(int(pill.height * s), 1)), Image.BILINEAR)
        im.alpha_composite(g, ((W - g.width) // 2, (KW_H - g.height) // 2))
        im.alpha_composite(p, ((W - p.width) // 2, (KW_H - p.height) // 2))
        if fade < 1:
            im.putalpha(im.getchannel("A").point(lambda v: int(v * fade)))
        return im

    return _encode(frame, out, (W, KW_H), int(dur * FPS), alpha=True), KW_Y


def hook_overlay(headline: str, kicker: str, out: Path, dur: float, start: float = 0.0) -> Path:
    """Headline over the first shot: dark top gradient, the kicker pill slides in, then the words appear one by
    one (from `start`, after the punch). Full-frame transparent clip, same place as the old still hook."""
    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grad = Image.new("L", (1, 900))
    for y in range(900):
        grad.putpixel((0, y), int(215 * (1 - y / 900) ** 1.4))
    shade = Image.new("RGBA", (W, 900), (8, 12, 24, 255))
    shade.putalpha(grad.resize((W, 900)))
    base.alpha_composite(shade)
    probe = ImageDraw.Draw(base)
    lines = visuals._wrap(probe, headline, font(80), W - 150)[:3]
    words = [(li, w) for li, ln in enumerate(lines) for w in ln.split()]
    step = min(0.09, 1.2 / max(len(words), 1))
    y_text = 270 if kicker else 170
    sp = probe.textlength(" ", font=font(80))
    done = start + 0.25 + step * len(words) + 0.2

    def frame(t):
        if t > done and t - 1 / FPS > done:
            return None
        im = base.copy()
        d = ImageDraw.Draw(im)
        lt = t - start
        if kicker:
            p = ease_out(_phase(lt, 0.0, 0.3))
            fk = font(44)
            kw = d.textlength(kicker, font=fk)
            x = 72 - 120 * (1 - p)
            d.rounded_rectangle([x, 170, x + kw + 40, 240], radius=12, fill=RED + (int(255 * p),))
            d.text((x + 20, 176), kicker, font=fk, fill=WHITE + (int(255 * p),))
        x = {li: 72 for li in range(len(lines))}
        for k, (li, w) in enumerate(words):
            p = ease_out(_phase(lt, 0.25 + step * k, 0.15))
            ww = d.textlength(w, font=font(80))
            if p > 0:
                y = y_text + li * 104 + 18 * (1 - p)
                d.text((x[li] + 4, y + 3), w, font=font(80), fill=(0, 0, 0, int(160 * p)))
                d.text((x[li], y), w, font=font(80), fill=WHITE + (int(255 * p),))
            x[li] += ww + sp
        return im

    return _encode(frame, out, (W, H), max(int(dur * FPS), 1), alpha=True)
