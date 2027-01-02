"""Frames for long-form scenes (1920x1080), drawn with Pillow: on-screen words, subtitles, chapter cards,
name cards, and full-screen graphics (Nepal map, world map, bar chart). Reuses the Reels' easing, number
counter and encoder (pipeline/motion.py); only the canvas size and the 16:9 layout are new here.

World outlines: assets/maps/world.geo.json from github.com/johan/world.geo.json (public domain, Unlicense).

Style (modelled on Nepali explainer channels): dark navy, gold condensed words with a black outline,
red accents; Latin text in Anton, Nepali text in Mukta (both SIL Open Font License).
"""
import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from pipeline.motion import NUM, _counting, ease_back, ease_out

from .plan import Cue

W, H, FPS = 1920, 1080, 30
ROOT = Path(__file__).resolve().parent.parent
FONTS = Path(os.getenv("LONGFORM_FONTS", ROOT / "assets" / "fonts"))
NAVY, NAVY2 = (18, 28, 62), (34, 50, 104)      # brighter than the first cut
GOLD, RED, WHITE, GREY = (255, 199, 44), (228, 30, 38), (255, 255, 255), (170, 178, 196)
PURPLE, BLUE = (125, 40, 190), (20, 95, 210)
LAND, EDGE = (38, 48, 78), (70, 84, 120)
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
COUNTABLE = re.compile(r"[0-9][0-9.,]*(?=[ %]|$)")
CHAPTERS = 8
CARD = 1.6            # seconds of chapter card at the start of a chapter
POP = 0.35            # seconds a word takes to pop in


# ---------- fonts and text ----------

@lru_cache(maxsize=128)
def font(kind: str, size: int):
    name = {"latin": "Anton-Regular.ttf", "nepali": "Mukta-ExtraBold.ttf", "sub": "Mukta-Bold.ttf"}[kind]
    return ImageFont.truetype(str(FONTS / name), max(int(size), 8))


def runs(text: str) -> list[tuple[str, bool]]:
    """Split text into (piece, is_nepali) runs; spaces stay with the run before them."""
    out: list[tuple[str, bool]] = []
    for ch in text:
        nep = bool(DEVANAGARI.match(ch)) if not ch.isspace() else (out[-1][1] if out else False)
        if out and out[-1][1] == nep:
            out[-1] = (out[-1][0] + ch, nep)
        else:
            out.append((ch, nep))
    return out


def _run_font(nep: bool, size: int):
    return font("nepali", int(size * 1.08)) if nep else font("latin", size)


def text_width(text: str, size: int) -> float:
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    return sum(d.textlength(t, font=_run_font(n, size)) for t, n in runs(text))


def fit(text: str, size: int, max_w: int, floor: int = 40) -> int:
    while size > floor and text_width(text, size) > max_w:
        size -= 6
    return size


def word_layer(text: str, size: int, fill=GOLD, stroke: int = 8, stroke_fill=(0, 0, 0)) -> Image.Image:
    """Big display words (Latin + Nepali mixed) with outline and soft shadow, cropped tight."""
    w = int(text_width(text, size)) + stroke * 4 + 40
    h = int(size * 1.9)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x, base = stroke * 2 + 20, int(size * 1.3)
    for t, nep in runs(text):
        f = _run_font(nep, size)
        d.text((x, base), t, font=f, fill=fill, anchor="ls", stroke_width=stroke, stroke_fill=stroke_fill)
        x += d.textlength(t, font=f)
    shadow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    shadow.putalpha(im.getchannel("A").point(lambda a: int(a * 0.55)))
    out = Image.new("RGBA", (w + 12, h + 12), (0, 0, 0, 0))
    out.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(8)), (10, 10))
    out.alpha_composite(im, (0, 0))
    box = out.getbbox()
    return out.crop(box) if box else out


def wrap(text: str, f, max_w: int) -> list[str]:
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if cur and d.textlength(trial, font=f) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


# ---------- pieces drawn on the overlay ----------

def paste_center(canvas: Image.Image, layer: Image.Image, cx: int, cy: int, scale: float = 1.0, alpha: float = 1.0):
    if scale != 1.0:
        layer = layer.resize((max(1, int(layer.width * scale)), max(1, int(layer.height * scale))), Image.BILINEAR)
    if alpha < 1.0:
        layer = layer.copy()
        layer.putalpha(layer.getchannel("A").point(lambda a: int(a * alpha)))
    canvas.alpha_composite(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)))


@lru_cache(maxsize=64)
def subtitle_layer(text: str) -> Image.Image:
    f = font("sub", 50)
    lines = wrap(text, f, 1500)[:3]
    d0 = ImageDraw.Draw(Image.new("L", (4, 4)))
    tw = max(d0.textlength(ln, font=f) for ln in lines)
    lh = 66
    im = Image.new("RGBA", (int(tw) + 60, lh * len(lines) + 28), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=18, fill=(0, 0, 0, 165))
    for i, ln in enumerate(lines):
        lw = d.textlength(ln, font=f)
        d.text(((im.width - lw) / 2, 10 + i * lh), ln, font=f, fill=WHITE)
    return im


@lru_cache(maxsize=16)
def chrome_layer(chapter: int, title: str) -> Image.Image:
    """Always-on corner marks: channel name (left) and chapter tag (right)."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.text((40, 30), "NEPAL CANVAS EXPLAINED", font=font("latin", 30), fill=(255, 255, 255, 190))
    d.rectangle((40, 72, 110, 76), fill=RED + (230,))
    if chapter > 1:
        tag = f"{chapter} / {CHAPTERS}   {title.upper()}"
        f = font("latin", 28)
        tw = d.textlength(tag, font=f)
        d.rounded_rectangle((W - tw - 80, 24, W - 30, 76), radius=12, fill=(0, 0, 0, 140))
        d.text((W - tw - 55, 30), tag, font=f, fill=GOLD + (235,))
    return im


@lru_cache(maxsize=16)
def chapter_card(chapter: int, title: str) -> Image.Image:
    im = Image.new("RGBA", (W, H), (4, 6, 16, 175))
    d = ImageDraw.Draw(im)
    big = word_layer(f"{chapter} / {CHAPTERS}", 210)
    paste_center(im, big, W // 2, 430)
    t = title.upper()
    tl = word_layer(t, fit(t, 96, 1600), WHITE, 6)
    paste_center(im, tl, W // 2, 640)
    d.rectangle((W // 2 - 90, 730, W // 2 + 90, 740), fill=RED + (255,))
    return im


@lru_cache(maxsize=32)
def name_card(name: str, role: str) -> Image.Image:
    fn, fr = font("latin", 58), font("sub", 40)
    d0 = ImageDraw.Draw(Image.new("L", (4, 4)))
    w = int(max(d0.textlength(name.upper(), font=fn), d0.textlength(role, font=fr))) + 80
    im = Image.new("RGBA", (w + 14, 170), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 14, 169), fill=RED + (255,))
    d.rectangle((14, 0, w + 13, 98), fill=(0, 0, 0, 200))
    d.rectangle((14, 98, w + 13, 169), fill=GOLD + (255,))
    d.text((44, 14), name.upper(), font=fn, fill=WHITE)
    d.text((44, 104), role, font=fr, fill=NAVY)
    return im


@lru_cache(maxsize=4)
def versus_layer() -> Image.Image:
    im = Image.new("RGBA", (1500, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = font("latin", 130)
    for x0, label, col in ((0, "NCELL", PURPLE), (960, "NTC", BLUE)):
        d.rounded_rectangle((x0, 40, x0 + 540, 230), radius=30, fill=col + (255,), outline=WHITE, width=7)
        lw = d.textlength(label, font=f)
        d.text((x0 + 270 - lw / 2, 135), label, font=f, fill=WHITE, anchor="lm")
    vs = word_layer("VS", 170)
    im.alpha_composite(vs, (750 - vs.width // 2, 130 - vs.height // 2))
    return im


# ---------- one cue, animated ----------

def _count(text: str, p: float) -> str:
    return _counting(text, p) if COUNTABLE.search(text) else text


def _count_to(start: str, end: str, p: float) -> str:
    a, b = NUM.search(start), NUM.search(end)
    if not (a and b):
        return end if p >= 1 else start
    x0 = float(a.group(0).replace(",", ""))
    x1 = float(b.group(0).replace(",", ""))
    dec = len(b.group(0).split(".")[1]) if "." in b.group(0) else 0
    cur = f"{x0 + (x1 - x0) * p:.{dec}f}"
    return end if p >= 1 else end[:b.start()] + cur + end[b.end():]


@lru_cache(maxsize=512)
def _cue_layer(text: str, small: str, size: int, fill: tuple) -> Image.Image:
    main = word_layer(text, size, fill)
    if not small:
        return main
    sub = word_layer(small, int(size * 0.42), WHITE, 5)
    im = Image.new("RGBA", (max(main.width, sub.width), main.height + sub.height + 10), (0, 0, 0, 0))
    im.alpha_composite(main, ((im.width - main.width) // 2, 0))
    im.alpha_composite(sub, ((im.width - sub.width) // 2, main.height + 10))
    return im


def animating(cue: Cue, t: float, dur: float) -> bool:
    """True while the cue is still moving at local time t (so its frame must be redrawn)."""
    settle = {"count_to": 2.0, "name": 0.6, "date": 1.0}.get(cue.kind, 1.0)
    return cue.kind == "question" or t < settle or t > dur - 0.3


def draw_cue(canvas: Image.Image, cue: Cue, t: float, dur: float, top: bool):
    """Draw `cue` at local time t of its window."""
    cy = 200 if top else 470
    base = 120 if top else 170
    fade = 1.0 - ease_out((t - (dur - 0.3)) / 0.3) if t > dur - 0.3 else 1.0
    pop = ease_back(t / POP)
    if cue.kind == "name":
        card = name_card(cue.data["name"], cue.data["role"])
        x = int(-card.width + (card.width + 80) * ease_out(t / 0.5))
        layer = card if fade >= 1 else card.copy()
        if fade < 1:
            layer.putalpha(layer.getchannel("A").point(lambda a: int(a * fade)))
        canvas.alpha_composite(layer, (x, 640))
    elif cue.kind == "versus":
        paste_center(canvas, versus_layer(), W // 2, cy, 0.7 + 0.3 * pop, fade)
    elif cue.kind == "question":
        s = 1.0 + 0.04 * math.sin(t * 4)
        paste_center(canvas, _cue_layer("?", "", 420, GOLD), W // 2, 450, s * (0.7 + 0.3 * pop), fade)
    elif cue.kind == "date":
        n = max(1, int(len(cue.text) * ease_out(t / 0.8)))
        layer = _cue_layer(cue.text[:n], "", fit(cue.text, base, 1500), WHITE)
        paste_center(canvas, layer, W // 2, cy, 1.0, fade)
        bar = int(700 * ease_out((t - 0.3) / 0.6))
        if bar > 0:
            ImageDraw.Draw(canvas).rectangle((W // 2 - bar // 2, cy + layer.height // 2 + 8,
                                              W // 2 + bar // 2, cy + layer.height // 2 + 20), fill=RED + (int(255 * fade),))
    elif cue.kind == "count_to":
        txt = _count_to(cue.data["start"], cue.data["end"], ease_out((t - 0.2) / 1.6))
        paste_center(canvas, _cue_layer(txt, cue.small, fit(cue.data["end"], base, 1500), GOLD), W // 2, cy, 1.0, fade)
    else:
        txt = _count(cue.text, ease_out(t / 0.9))
        paste_center(canvas, _cue_layer(txt, cue.small, fit(cue.text, base, 1500), GOLD), W // 2, cy,
                     0.75 + 0.25 * pop, fade)


# ---------- full-screen graphics (opaque) ----------

@lru_cache(maxsize=1)
def navy_background() -> Image.Image:
    im = Image.new("RGB", (W, H), NAVY)
    glow = Image.new("RGB", (W // 4, H // 4), NAVY)
    g = ImageDraw.Draw(glow)
    g.ellipse((W // 8 - 260, -40, W // 8 + 260, 200), fill=NAVY2)
    im.paste(glow.filter(ImageFilter.GaussianBlur(50)).resize((W, H), Image.BILINEAR))
    d = ImageDraw.Draw(im, "RGBA")
    for x in range(0, W, 80):
        d.line((x, 0, x, H), fill=(255, 255, 255, 10))
    for y in range(0, H, 80):
        d.line((0, y, W, y), fill=(255, 255, 255, 10))
    return im


def _rings(geom: dict):
    if geom["type"] == "Polygon":
        yield from geom["coordinates"]
    elif geom["type"] == "MultiPolygon":
        for poly in geom["coordinates"]:
            yield from poly


@lru_cache(maxsize=1)
def world_features() -> list[dict]:
    return json.loads((ROOT / "assets" / "maps" / "world.geo.json").read_text())["features"]


ALIASES = {"UK": "United Kingdom", "USA": "United States of America"}
PINS = {"Saint Kitts and Nevis": (-62.75, 17.3)}     # too small for the 1:110m outlines


def _world_xy(lon: float, lat: float) -> tuple[float, float]:
    """Equirectangular, cropped to latitudes 72N..-45S, filling the frame."""
    return (lon + 180) / 360 * W, (72 - lat) / 117 * H


@lru_cache(maxsize=8)
def world_base(highlight: tuple[str, ...]) -> tuple[Image.Image, list[tuple[float, float]]]:
    im = navy_background().copy()
    d = ImageDraw.Draw(im, "RGBA")
    names = {ALIASES.get(n, n) for n in highlight}
    centres = []
    for f in world_features():
        name = f["properties"]["name"]
        if name == "Nepal":            # drawn below from the official 2020 map instead
            continue
        hot = name in names
        pts_all = []
        for ring in _rings(f["geometry"]):
            pts = [_world_xy(x, y) for x, y in ring]
            pts_all += pts
            d.polygon(pts, fill=(GOLD if hot else RED if name == "Nepal" else LAND) + (255,),
                      outline=EDGE + (255,))
        if hot and pts_all:
            xs, ys = zip(*pts_all)
            centres.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))
    feats = json.loads((ROOT / "assets" / "maps" / "npl_districts_2020.geojson").read_text())["features"]
    for f in feats:                    # Nepal with Limpiyadhura, Lipulekh and Kalapani (2020 map)
        for ring in _rings(f["geometry"]):
            d.polygon([_world_xy(x, y) for x, y in ring], fill=RED + (255,))
    for n in names:
        if n in PINS:
            centres.append(_world_xy(*PINS[n]))
    return im, centres


def world_frame(countries: list[str], t: float) -> Image.Image:
    base, centres = world_base(tuple(countries))
    im = base.copy()
    d = ImageDraw.Draw(im, "RGBA")
    nepal = _world_xy(84.1, 28.4)
    p = ease_out((t - 0.6) / 1.6)
    for cx, cy in centres:                       # an arc from the country to Nepal draws itself
        steps = max(2, int(60 * p))
        pts = []
        for i in range(steps + 1):
            u = i / 60
            x = cx + (nepal[0] - cx) * u
            y = cy + (nepal[1] - cy) * u - math.sin(math.pi * u) * 180
            pts.append((x, y))
        if len(pts) > 1:
            d.line(pts, fill=GOLD + (255,), width=6)
        r = 14 + 10 * abs(math.sin(t * 3))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=WHITE + (230,), width=4)
    r = 12 + 14 * abs(math.sin(t * 3))
    d.ellipse((nepal[0] - r, nepal[1] - r, nepal[0] + r, nepal[1] + r), outline=RED + (255,), width=5)
    return _zoom(im, 1.0 + 0.05 * min(t / 8, 1))


@lru_cache(maxsize=1)
def nepal_base() -> Image.Image:
    feats = json.loads((ROOT / "assets" / "maps" / "npl_districts_2020.geojson").read_text())["features"]
    rings = [r for f in feats for r in _rings(f["geometry"])]
    xs = [x for r in rings for x, _ in r]
    ys = [y for r in rings for _, y in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    k = min(1500 / (x1 - x0), 620 / ((y1 - y0) * 1.1))
    ox, oy = (W - (x1 - x0) * k) / 2, 250

    def xy(x, y):
        return ox + (x - x0) * k, oy + (y1 - y) * k * 1.1

    im = navy_background().copy()
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    for r in rings:
        g.line([xy(*p) for p in r], fill=GOLD + (200,), width=10)
    im.paste(glow.filter(ImageFilter.GaussianBlur(14)), (0, 0), glow.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(im, "RGBA")
    for r in rings:
        d.polygon([xy(*p) for p in r], fill=LAND + (255,), outline=GOLD + (255,))
    return im


def nepal_frame(t: float) -> Image.Image:
    return _zoom(nepal_base(), 1.0 + 0.06 * min(t / 10, 1))


def chart_frame(a: tuple[str, float], b: tuple[str, float], t: float) -> Image.Image:
    im = navy_background().copy()
    d = ImageDraw.Draw(im, "RGBA")
    p = ease_out((t - 0.3) / 1.4)
    for i, ((label, val), col) in enumerate(((a, BLUE), (b, PURPLE))):
        y = 400 + i * 230
        length = int(1100 * val / 100 * p)
        d.rounded_rectangle((420, y, 420 + max(length, 8), y + 150), radius=20, fill=col + (255,))
        lab = word_layer(label.upper(), 90, WHITE, 6)
        im.paste(lab, (390 - lab.width, y + 75 - lab.height // 2), lab)
        num = word_layer(f"{val * p:.2f}%", 96, GOLD, 7)
        im.paste(num, (440 + max(length, 8), y + 75 - num.height // 2), num)
    return im


def _zoom(im: Image.Image, z: float) -> Image.Image:
    if z <= 1.0001:
        return im
    w, h = int(W / z), int(H / z)
    x, y = (W - w) // 2, (H - h) // 2
    return im.crop((x, y, x + w, y + h)).resize((W, H), Image.BILINEAR)


@lru_cache(maxsize=1)
def end_card() -> Image.Image:
    im = navy_background().copy().convert("RGBA")
    paste_center(im, word_layer("NEPAL CANVAS EXPLAINED", 120), 640, 380)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((390, 500, 890, 610), radius=20, fill=RED)
    f = font("latin", 70)
    lw = d.textlength("SUBSCRIBE", font=f)
    d.text((640 - lw / 2, 555), "SUBSCRIBE", font=f, fill=WHITE, anchor="lm")
    line = "अर्को कहानीमा भेटौँला"
    f2 = font("sub", 56)
    d.text((640 - d.textlength(line, font=f2) / 2, 650), line, font=f2, fill=GREY)
    return im
