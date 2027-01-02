"""Animated pictures for long-form shots (1920x1080), one function per picture name used in scripts:
`{anim: name key=value}`. Every function takes (t, dur, params) and returns an RGB frame. All drawn with
Pillow from simple shapes and text: no logos, no photos of people, no copied artwork.

Layout rule: the picture lives in the middle band (y 250-880); the top is kept for the big on-screen words
and the bottom for subtitles. Ncell is always purple, NTC always blue, money gold/green, warnings red.
"""
import json
import math
import random
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

from pipeline.motion import ease_back, ease_out

from . import graphics as g

W, H = g.W, g.H
BG1, BG2 = (18, 28, 62), (34, 50, 104)
PURPLE, BLUE, GOLD, RED, WHITE = g.PURPLE, g.BLUE, g.GOLD, g.RED, g.WHITE
GREEN, GREY, DARK = (40, 150, 86), (150, 160, 184), (12, 16, 34)
BRAND = {"NCELL": PURPLE, "NTC": BLUE, "MERO_MOBILE": (230, 120, 20), "UTL": (0, 150, 140),
         "HELLO_MOBILE": (210, 60, 120), "SMART_CELL": (90, 170, 40)}


# ---------- shared pieces ----------

@lru_cache(maxsize=1)
def background() -> Image.Image:
    """Brighter navy than the first cut: soft vertical gradient and a faint grid."""
    im = Image.new("RGB", (W, H), BG1)
    d = ImageDraw.Draw(im)
    for y in range(H):
        k = y / H
        d.line((0, y, W, y), fill=tuple(int(BG1[i] + (BG2[i] - BG1[i]) * (1 - abs(k - 0.45) * 1.6)) for i in range(3)))
    d = ImageDraw.Draw(im, "RGBA")
    for x in range(0, W, 80):
        d.line((x, 0, x, H), fill=(255, 255, 255, 14))
    for y in range(0, H, 80):
        d.line((0, y, W, y), fill=(255, 255, 255, 14))
    return im


def canvas() -> Image.Image:
    return background().copy().convert("RGBA")


def finish(im: Image.Image, t: float, dur: float) -> Image.Image:
    """Slow push-in over the whole shot, so nothing is ever a still picture."""
    return g._zoom(im.convert("RGB"), 1.0 + 0.045 * min(t / max(dur, 0.1), 1.0))


def pop(t: float, start: float = 0.0, length: float = 0.4) -> float:
    return ease_back((t - start) / length) if t > start else 0.0


def ease(t: float, start: float = 0.0, length: float = 0.6) -> float:
    return ease_out((t - start) / length)


def chip(text: str, color, size: int = 90, pad: int = 34) -> Image.Image:
    label = g.word_layer(text.replace("_", " "), size, WHITE, 0)
    im = Image.new("RGBA", (label.width + pad * 2, label.height + pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=24, fill=color + (255,),
                                         outline=WHITE + (255,), width=5)
    im.alpha_composite(label, (pad, pad // 2))
    return im


def text(s: str, size: int, fill=WHITE, stroke: int = 6) -> Image.Image:
    return g.word_layer(s.replace("_", " "), size, fill, stroke)


def put(im: Image.Image, layer: Image.Image, cx: float, cy: float, scale: float = 1.0, alpha: float = 1.0):
    if scale <= 0.01 or alpha <= 0.01:
        return
    g.paste_center(im, layer, int(cx), int(cy), scale, min(alpha, 1.0))


@lru_cache(maxsize=16)
def person(color=GREY, size: int = 60) -> Image.Image:
    im = Image.new("RGBA", (size, int(size * 1.6)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = size * 0.28
    d.ellipse((size / 2 - r, 0, size / 2 + r, 2 * r), fill=color + (255,))
    d.rounded_rectangle((size * 0.12, 2 * r + 6, size * 0.88, size * 1.6 - 1), radius=int(size * 0.3), fill=color + (255,))
    return im


@lru_cache(maxsize=16)
def sim_icon(color, size: int = 80, label: str = "") -> Image.Image:
    w, h = size, int(size * 1.3)
    im = Image.new("RGBA", (w + 8, h + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = w // 4
    d.polygon([(c + 4, 4), (w + 4, 4), (w + 4, h + 4), (4, h + 4), (4, c + 4)], fill=color + (255,), outline=WHITE + (255,))
    cw, ch = w // 2, h // 3
    x, y = 4 + (w - cw) // 2, 4 + h // 2 - ch // 3
    d.rounded_rectangle((x, y, x + cw, y + ch), radius=max(2, size // 16), fill=GOLD + (255,))
    if label:
        t = text(label, max(14, size // 3), WHITE, 2)
        im.alpha_composite(t, ((im.width - t.width) // 2, max(0, y + ch + 4)))
    return im


@lru_cache(maxsize=4)
def note(size: int = 220) -> Image.Image:
    """A stylised rupee note (not a copy of a real banknote)."""
    w, h = size, int(size * 0.48)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=10, fill=GREEN + (255,), outline=(200, 235, 200, 255), width=4)
    d.ellipse((w * 0.36, h * 0.14, w * 0.64, h * 0.86), outline=(200, 235, 200, 255), width=4)
    f = g.font("nepali", int(h * 0.5))
    d.text((w / 2, h / 2), "रु", font=f, fill=(230, 250, 230), anchor="mm")
    return im


@lru_cache(maxsize=4)
def phone_icon(size: int = 120) -> Image.Image:
    w, h = size, int(size * 2)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=18, fill=(60, 66, 80, 255), outline=WHITE + (255,), width=4)
    d.rectangle((w * 0.15, h * 0.1, w * 0.85, h * 0.4), fill=(150, 200, 120, 255))
    for r in range(4):
        for c in range(3):
            x, y = w * (0.2 + c * 0.25), h * (0.5 + r * 0.11)
            d.rounded_rectangle((x, y, x + w * 0.15, y + h * 0.06), radius=4, fill=(200, 205, 215, 255))
    return im


def cross(im: Image.Image, cx, cy, size, p: float):
    if p <= 0:
        return
    d = ImageDraw.Draw(im)
    s = size * p
    d.line((cx - s, cy - s, cx + s, cy + s), fill=RED, width=22)
    if p > 0.5:
        s2 = size * (p - 0.5) * 2
        d.line((cx + s2, cy - s2, cx - s2, cy + s2), fill=RED, width=22)


def rings(im: Image.Image, cx, cy, t, color=GOLD, base=80):
    d = ImageDraw.Draw(im, "RGBA")
    for k in range(3):
        ph = (t * 0.8 + k / 3) % 1.0
        r = base + ph * 260
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=color + (int(200 * (1 - ph)),), width=6)


def params_pair(v: str) -> tuple[str, float]:
    name, _, num = v.partition(":")
    return name, float(num)


# ---------- the pictures ----------

def price_drop(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    stage = int(p.get("stage", 1))
    base = 790
    h1 = 430 * ease(t, 0.1, 0.9) if stage == 1 else 470
    d.rounded_rectangle((560, base - h1, 860, base), radius=16, fill=PURPLE)
    put(im, text("2016", 50, WHITE, 4), 710, base + 36)
    if stage == 2:
        h2 = max(8, 22 * ease(t, 0.4, 0.5))
        d.rounded_rectangle((1060, base - h2, 1360, base), radius=8, fill=RED)
        put(im, text("2023", 50, WHITE, 4), 1210, base + 36)
        k = ease(t, 0.7, 0.8)
        if k > 0:
            x0, y0, x1, y1 = 880, base - h1 + 40, 1040, base - 60
            xe, ye = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
            d.line((x0, y0, xe, ye), fill=RED, width=16)
            if k > 0.95:
                d.polygon([(x1 + 10, y1 + 14), (x1 - 40, y1 - 6), (x1 - 6, y1 - 44)], fill=RED)
    return finish(im, t, dur)


def years(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    if p.get("mode") == "licence":
        x0, x1, y = 260, 1660, 600
        yr = lambda v: x0 + (x1 - x0) * (v - 2004) / 25   # noqa: E731
        d.rounded_rectangle((x0, y - 30, x1, y + 30), radius=30, fill=(60, 70, 110))
        k = ease(t, 0.2, 1.2)
        d.rounded_rectangle((yr(2016), y - 30, yr(2016) + (x1 - yr(2016)) * k, y + 30), radius=30, fill=PURPLE)
        if t > 1.4:
            d.rounded_rectangle((yr(2023), y - 30, x1, y + 30), radius=30, fill=RED)
        for v, lab in ((2004, "2004"), (2016, "BOUGHT 2016"), (2023, "SOLD 2023"), (2029, "2029")):
            put(im, text(lab, 44, WHITE, 4), yr(v), y + 80)
            d.ellipse((yr(v) - 12, y - 12, yr(v) + 12, y + 12), fill=WHITE)
        put(im, text("13 YEARS LEFT", 52, GOLD, 5), (yr(2016) + x1) / 2, y - 90, 1, ease(t, 0.6))
        put(im, text("6 YEARS LEFT", 52, RED, 5), (yr(2023) + x1) / 2, y - 160, 1, ease(t, 1.6))
    else:
        x0, x1, y = 360, 1560, 600
        d.line((x0, y, x1, y), fill=GREY, width=10)
        for i, v in enumerate(range(2016, 2024)):
            x = x0 + (x1 - x0) * i / 7
            d.ellipse((x - 10, y - 10, x + 10, y + 10), fill=WHITE)
            put(im, text(str(v), 40, WHITE, 3), x, y + 60)
        k = ease(t, 0.2, max(1.0, dur - 0.8))
        x = x0 + (x1 - x0) * k
        d.ellipse((x - 30, y - 30, x + 30, y + 30), fill=GOLD, outline=WHITE, width=5)
    return finish(im, t, dur)


def question(t, dur, p):
    im = canvas()
    rings(im, W // 2, 560, t)
    put(im, text("?", 380, GOLD, 10), W // 2, 560, (0.6 + 0.4 * pop(t)) * (1 + 0.03 * math.sin(t * 5)))
    return finish(im, t, dur)


def sim_card(t, dur, p):
    im = canvas()
    brand = p.get("brand", "NCELL")
    layer = sim_icon(BRAND.get(brand, PURPLE), 300, brand)
    layer = layer.rotate(6 * math.sin(t * 1.5), resample=Image.BICUBIC, expand=True)
    put(im, layer, W // 2, 570, 0.5 + 0.5 * pop(t))
    if p.get("cross"):
        cross(im, W // 2, 570, 230, ease(t, 0.5, 0.6))
    return finish(im, t, dur)


def faceoff(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im, "RGBA")
    k = ease(t, 0, 0.7)
    d.rectangle((0, 230, int(W / 2 * k), 900), fill=PURPLE + (215,))
    d.rectangle((W - int(W / 2 * k), 230, W, 900), fill=BLUE + (215,))
    put(im, sim_icon(PURPLE, 200, "NCELL"), W * 0.25, 540, k)
    put(im, sim_icon(BLUE, 200, "NTC"), W * 0.75, 540, k)
    put(im, text("VS", 200, GOLD, 10), W // 2, 560, pop(t, 0.5) * (1 + 0.04 * math.sin(t * 6)))
    return finish(im, t, dur)


def topics(t, dur, p):
    im = canvas()
    items = [("TAX", GOLD), ("COURT", RED), ("FOREIGN MONEY", GREEN), ("OWNER?", PURPLE)]
    step = max(0.35, (dur - 0.6) / len(items))
    for i, (lab, col) in enumerate(items):
        put(im, chip(lab, col, 70), 300 + i * 440, 560, pop(t, i * step))
    return finish(im, t, dur)


@lru_cache(maxsize=1)
def nepal_rings() -> list:
    feats = json.loads((g.ROOT / "assets" / "maps" / "npl_districts_2020.geojson").read_text())["features"]
    return [r for f in feats for r in g._rings(f["geometry"])]


def _nepal_xy(box=(260, 250, 1660, 860)):
    rs = nepal_rings()
    xs = [x for r in rs for x, _ in r]
    ys = [y for r in rs for _, y in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    k = min((box[2] - box[0]) / (x1 - x0), (box[3] - box[1]) / ((y1 - y0) * 1.1))
    ox = box[0] + ((box[2] - box[0]) - (x1 - x0) * k) / 2
    oy = box[1] + ((box[3] - box[1]) - (y1 - y0) * 1.1 * k) / 2
    return lambda x, y: (ox + (x - x0) * k, oy + (y1 - y) * k * 1.1)


@lru_cache(maxsize=1)
def nepal_layer() -> Image.Image:
    xy = _nepal_xy()
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in nepal_rings():
        gd.line([xy(*q) for q in r], fill=GOLD + (210,), width=12)
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(im)
    for r in nepal_rings():
        d.polygon([xy(*q) for q in r], fill=(52, 66, 110, 255), outline=GOLD + (255,))
    return im


def nepal_map(t, dur, p):
    im = canvas()
    k = ease(t, 0, 0.9)
    layer = nepal_layer()
    if k < 1:
        mask = Image.new("L", (W, H), 0)
        r = k * 1200
        ImageDraw.Draw(mask).ellipse((W / 2 - r, H / 2 - r, W / 2 + r, H / 2 + r), fill=255)
        layer = Image.composite(layer, Image.new("RGBA", (W, H), (0, 0, 0, 0)), mask)
    im.alpha_composite(layer)
    x, y = _nepal_xy()(85.32, 27.71)                 # Kathmandu
    if t > 0.9:
        rings(im, x, y, t, BLUE, 20)
        ImageDraw.Draw(im).ellipse((x - 16, y - 16, x + 16, y + 16), fill=BLUE, outline=WHITE, width=4)
    return finish(im, t, dur)


def people(t, dur, p):
    im = canvas()
    icon = person(GREY, 46)
    hot = person(GOLD, 46)
    for i in range(80):
        r, c = divmod(i, 20)
        x, y = 360 + c * 62, 380 + r * 96
        put(im, hot if i == 47 else icon, x, y, 1, ease(t, i * 0.008, 0.3))
    if t > 1.0:
        x, y = 360 + 7 * 62, 380 + 2 * 96
        rings(im, x, y, t, GOLD, 20)
    return finish(im, t, dur)


def ownership(t, dur, p):
    im = canvas()
    a, av = params_pair(p.get("a", "A:50"))
    b, bv = params_pair(p.get("b", "B:50"))
    col = BLUE if p.get("color") == "blue" else PURPLE
    d = ImageDraw.Draw(im)
    cx, cy, r = 700, 560, 270
    k = ease(t, 0.1, 1.2)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(70, 80, 120))
    d.pieslice((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * av / 100 * k, fill=col)
    d.ellipse((cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.55), fill=BG2)
    dec = len(p.get("a", "").split(".")[1]) if "." in p.get("a", "") else 0
    put(im, text(f"{av * k:.{dec}f}%", 80, GOLD, 6), cx, cy)
    put(im, chip(a, col, 60), 1330, 470, pop(t, 0.3))
    put(im, chip(f"{b} {bv:g}%", (90, 100, 140), 50), 1330, 650, pop(t, 0.6))
    return finish(im, t, dur)


def single_player(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    for i, x in enumerate((460, 1460)):
        d.rounded_rectangle((x - 170, 420, x + 170, 700), radius=24, outline=GREY, width=5)
        put(im, text("EMPTY", 50, GREY, 0), x, 560, 1, 0.7)
    put(im, sim_icon(BLUE, 220, "NTC"), W // 2, 560, pop(t))
    put(im, text("ONLY ONE", 60, GOLD, 5), W // 2, 820, 1, ease(t, 0.6))
    return finish(im, t, dur)


def launch(t, dur, p):
    im = canvas()
    label = p.get("label", "MERO_MOBILE")
    y = 900 - 360 * ease(t, 0, 0.8)
    put(im, chip(label, BRAND.get(label, GOLD), 110), W // 2, y)
    rnd = random.Random(7)
    d = ImageDraw.Draw(im)
    if t > 0.7:
        for _ in range(70):
            ang, sp = rnd.uniform(0, 2 * math.pi), rnd.uniform(200, 700)
            s = (t - 0.7)
            x, y2 = W / 2 + math.cos(ang) * sp * s, 540 + math.sin(ang) * sp * s + 300 * s * s
            col = rnd.choice([GOLD, RED, WHITE, (230, 120, 20)])
            d.rectangle((x, y2, x + 14, y2 + 8), fill=col)
    return finish(im, t, dur)


def old_phones(t, dur, p):
    im = canvas()
    for i, x in enumerate((560, 960, 1360)):
        put(im, phone_icon(140), x, 560 + 18 * math.sin(t * 2 + i), pop(t, i * 0.2))
    return finish(im, t, dur)


def world(t, dur, p):
    countries = [c.replace("_", " ") for c in p.get("countries", "").split(",") if c]
    return g.world_frame(countries, t)


def chain(t, dur, p):
    im = canvas()
    n = int(p.get("count", 14))
    d = ImageDraw.Draw(im)
    if n == 1:
        put(im, chip("REYNOLDS HOLDINGS", (70, 80, 120), 80), W // 2, 560, pop(t))
        rings(im, W // 2, 560, t, GOLD, 200)
        return finish(im, t, dur)
    step = max(0.12, (dur - 0.8) / n)
    for i in range(n):
        r, c = divmod(i, 7)
        x, y = 330 + c * 210, 440 + r * 230
        on = t > i * step
        d.rounded_rectangle((x - 80, y - 80, x + 80, y + 80), radius=20, fill=(GOLD if on else (60, 70, 110)),
                            outline=WHITE, width=4)
        put(im, text(str(i + 1), 80, DARK if on else GREY, 0), x, y)
        if c < 6:
            d.line((x + 82, y, x + 128, y), fill=GOLD if on else GREY, width=8)
    return finish(im, t, dur)


def rebrand(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im, "RGBA")
    r = ease(t, 0.3, 1.2) * 1300
    d.ellipse((W / 2 - r, 560 - r, W / 2 + r, 560 + r), fill=PURPLE + (120,))
    out = ease(t, 0.1, 0.5)
    put(im, chip("MERO MOBILE", BRAND["MERO_MOBILE"], 90), W / 2 - out * 1400, 560, 1, 1 - out)
    put(im, chip("NCELL", PURPLE, 130), W / 2 + (1 - ease(t, 0.4, 0.6)) * 1400, 560)
    return finish(im, t, dur)


def tower(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im, "RGBA")
    d.polygon([(1150, 860), (1500, 330), (1620, 450), (1850, 860)], fill=(210, 220, 240, 230))   # mountain
    d.polygon([(1440, 420), (1500, 330), (1560, 420)], fill=WHITE + (255,))
    x, top, bot = 760, 330, 860
    d.line((x - 120, bot, x, top), fill=WHITE, width=10)
    d.line((x + 120, bot, x, top), fill=WHITE, width=10)
    for k in range(1, 6):
        y = top + (bot - top) * k / 6
        half = 120 * k / 6
        d.line((x - half, y, x + half, y), fill=WHITE, width=6)
    for k in range(3):
        ph = (t * 0.9 + k / 3) % 1
        rr = 60 + ph * 300
        d.arc((x - rr, top - rr, x + rr, top + rr), 200, 340, fill=GOLD + (int(255 * (1 - ph)),), width=10)
    return finish(im, t, dur)


def sims_vs_people(t, dur, p):
    im = canvas()
    ppl, sim = person(GREY, 34), sim_icon(PURPLE, 34)
    k = ease(t, 0.1, max(0.8, dur - 0.6))
    for i in range(int(100 * k)):
        r, c = divmod(i, 25)
        put(im, ppl, 300 + c * 54, 330 + r * 64)
    for i in range(int(115 * k)):
        r, c = divmod(i, 25)
        put(im, sim, 300 + c * 54, 640 + r * 56)
    put(im, text(f"{int(100 * k)} PEOPLE", 46, WHITE, 4), 1700, 420)
    put(im, text(f"{int(115 * k)} SIMS", 46, GOLD, 4), 1700, 720)
    return finish(im, t, dur)


def bars(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    a, av = params_pair(p.get("a", "A:1"))
    b, bv = params_pair(p.get("b", "B:1"))
    unit = p.get("unit", "")
    top = max(av, bv)
    k = ease(t, 0.1, 1.0)
    for i, (lab, v) in enumerate(((a, av), (b, bv))):
        x = 760 + i * 400
        h = 500 * v / top * k
        d.rounded_rectangle((x - 120, 840 - h, x + 120, 840), radius=16, fill=BRAND.get(lab, GOLD))
        put(im, text(f"{v * k:.0f} {unit}", 52, GOLD, 5), x, 840 - h - 50)
        put(im, text(lab, 56, WHITE, 5), x, 880)
    return finish(im, t, dur)


def companies(t, dur, p):
    im = canvas()
    names = ["NTC", "NCELL", "UTL", "HELLO_MOBILE", "SMART_CELL"]
    stage = int(p.get("stage", 1))
    layers = [chip(n, BRAND[n], 50) for n in names]
    gap = 40
    x = (W - sum(c.width for c in layers) - gap * (len(layers) - 1)) / 2
    for i, (n, c) in enumerate(zip(names, layers)):
        cx = x + c.width / 2
        put(im, c, cx, 560, pop(t, i * 0.15) if stage == 1 else 1, 0.45 if (stage == 2 and n == "UTL") else 1)
        if stage == 2 and n in ("HELLO_MOBILE", "SMART_CELL"):
            cross(im, cx, 560, 90, ease(t, 0.2 + (n == "SMART_CELL") * 0.3, 0.5))
        x += c.width + gap
    return finish(im, t, dur)


def tax_flow(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    mode = p.get("mode", "tax")
    if mode == "parent":
        put(im, chip("PARENT: REYNOLDS", (70, 80, 120), 60), W // 2, 380, pop(t))
        d.rounded_rectangle((560, 470, 1360, 800), radius=30, outline=GOLD, width=6)
        put(im, chip("NCELL", PURPLE, 90), W // 2, 640, pop(t, 0.3))
        put(im, text("SHARES SOLD ABOVE, NOT NCELL ITSELF", 44, WHITE, 4), W // 2, 860, 1, ease(t, 0.6))
        return finish(im, t, dur)
    left, right = (("TELIASONERA", "SELLER"), ("AXIATA", "BUYER")) if mode == "tax" else (("AXIATA", "SELLER"), ("SPECTRLITE UK", "BUYER"))
    put(im, chip(left[0], (70, 80, 120), 62), 420, 430, pop(t))
    put(im, text(left[1], 44, GREY, 3), 420, 530)
    put(im, chip(right[0], (70, 80, 120), 62), 1500, 430, pop(t, 0.2))
    put(im, text(right[1], 44, GREY, 3), 1500, 530)
    k = ease(t, 0.4, 0.8)
    d.line((660, 430, 660 + 580 * k, 430), fill=GOLD, width=12)
    put(im, note(150), 660 + 580 * k, 380, 1, k)
    if mode == "tax":
        put(im, chip("NEPAL: TAX?", RED, 64), W // 2, 740, pop(t, 0.9))
    return finish(im, t, dur)


def rupees(t, dur, p):
    im = canvas()
    rnd = random.Random(3)
    for i in range(18):
        col, row = i % 6, i // 6
        y = 820 - row * 60 - (1 - ease(t, i * 0.05, 0.4)) * 500
        put(im, note(230), 420 + col * 216, y, 1, ease(t, i * 0.05, 0.3))
    for i in range(8):                                  # a few notes drifting down
        x = rnd.uniform(200, 1700)
        y = (t * rnd.uniform(120, 220) + rnd.uniform(0, 600)) % 700 + 250
        layer = note(140).rotate(rnd.uniform(-30, 30) + t * 20, expand=True)
        put(im, layer, x, y, 1, 0.85)
    return finish(im, t, dur)


def _court_building(im, cx, cy):
    d = ImageDraw.Draw(im)
    d.polygon([(cx - 330, cy - 120), (cx, cy - 280), (cx + 330, cy - 120)], fill=(225, 230, 240))
    d.rectangle((cx - 310, cy - 120, cx + 310, cy - 90), fill=(200, 206, 220))
    for k in range(6):
        x = cx - 270 + k * 108
        d.rectangle((x - 22, cy - 90, x + 22, cy + 170), fill=(225, 230, 240))
    d.rectangle((cx - 340, cy + 170, cx + 340, cy + 210), fill=(200, 206, 220))


def court(t, dur, p):
    im = canvas()
    _court_building(im, 620, 560)
    label = p.get("label", "SUPREME_COURT")
    # gavel swings down at 0.6 s
    ang = 50 * (1 - ease(t, 0.2, 0.4)) if t < 0.6 else 0
    gavel = Image.new("RGBA", (420, 420), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gavel)
    gd.rectangle((190, 120, 230, 400), fill=(150, 90, 40))
    gd.rounded_rectangle((110, 60, 310, 150), radius=20, fill=(120, 70, 30))
    put(im, gavel.rotate(ang, center=(210, 400), resample=Image.BICUBIC), 1340, 520)
    ImageDraw.Draw(im).rectangle((1180, 740, 1500, 780), fill=(120, 70, 30))
    if t > 0.6:
        rings(im, 1340, 700, t - 0.6, GOLD, 30)
    col = GREEN if label == "NEPAL_WINS" else RED if label == "DISMISSED" else GOLD
    put(im, chip(label, col if col != GOLD else (70, 80, 120), 56), 620, 830, pop(t, 0.5))
    return finish(im, t, dur)


def hashtag(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    for i in range(5):
        y = 900 + i * 230 - t * 260
        if -100 < y < H:
            d.rounded_rectangle((560, y - 90, 1360, y + 90), radius=24, fill=(245, 246, 250))
            d.ellipse((590, y - 50, 690, y + 50), fill=(180, 186, 200))
            d.text((720, y - 30), "#NoTaxNoNcell", font=g.font("latin", 56), fill=BLUE)
            d.text((720, y + 30), "1.2K LIKES   860 SHARES", font=g.font("latin", 30), fill=(90, 96, 110))
    return finish(im, t, dur)


def report(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = 660, 260, 1260, 880
    d.rectangle((x0, y0, x1, y1), fill=(248, 246, 238))
    d.text((x0 + 40, y0 + 30), "छानबिन समितिको प्रतिवेदन", font=g.font("sub", 46), fill=DARK)
    n = int(12 * ease(t, 0.2, 1.2))
    for i in range(n):
        y = y0 + 130 + i * 48
        d.rectangle((x0 + 40, y, x1 - 40 - (i % 3) * 60, y + 16), fill=(180, 184, 196))
    if p.get("stamp"):
        s = pop(t, 0.6, 0.3)
        if s > 0:
            stamp = chip("NOT REAL", RED, 80).rotate(-14, expand=True, resample=Image.BICUBIC)
            put(im, stamp, (x0 + x1) / 2, 620, 2.2 - 1.2 * s, min(1, s * 1.5))
    return finish(im, t, dur)


def nta(t, dur, p):
    im = canvas()
    full = nepal_layer()
    crop = full.crop(full.getbbox())
    small = crop.resize((760, int(760 * crop.height / crop.width)), Image.LANCZOS)
    put(im, small, 520, 560, 1.0, ease(t, 0, 0.5))
    d = ImageDraw.Draw(im)
    d.rectangle((1000, 380, 1560, 800), fill=(225, 230, 240))
    for r in range(4):
        for c in range(5):
            d.rectangle((1035 + c * 102, 420 + r * 90, 1100 + c * 102, 480 + r * 90), fill=BLUE)
    put(im, chip("NTA", (70, 80, 120), 70), 1280, 330, pop(t))
    put(im, text("नेपाल दूरसञ्चार प्राधिकरण", 50, WHITE, 4), 1280, 850, 1, ease(t, 0.3))
    dots = "." * (1 + int(t * 2) % 3)
    put(im, text("PENDING" + dots, 46, GOLD, 4), 1280, 915)
    return finish(im, t, dur)


def chart(t, dur, p):
    return finish(g.chart_frame(params_pair(p.get("a", "NTC:50")), params_pair(p.get("b", "NCELL:50")), t), t, dur)


def fiber(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im, "RGBA")
    houses = [(460, 420), (760, 640), (1060, 420), (1360, 640), (1660, 420)]
    k = ease(t, 0.1, 1.2)
    for i in range(len(houses) - 1):
        (x0, y0), (x1, y1) = houses[i], houses[i + 1]
        seg = min(1.0, max(0.0, k * 4 - i))
        d.line((x0, y0, x0 + (x1 - x0) * seg, y0 + (y1 - y0) * seg), fill=BLUE + (255,), width=14)
    for x, y in houses:
        d.polygon([(x - 70, y - 10), (x, y - 80), (x + 70, y - 10)], fill=WHITE)
        d.rectangle((x - 55, y - 10, x + 55, y + 70), fill=(225, 230, 240))
    put(im, chip("NTC FIBER", BLUE, 56), 560, 860, pop(t, 0.6))
    put(im, chip("NCELL FIBER", PURPLE, 56), 1360, 860, pop(t, 0.8))
    cross(im, 1360, 860, 90, ease(t, 1.1, 0.5))
    return finish(im, t, dur)


def countdown(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    x0, x1, y = 300, 1620, 640
    yr = lambda v: x0 + (x1 - x0) * (v - 2004) / 25.7   # noqa: E731
    d.rounded_rectangle((x0, y - 28, x1, y + 28), radius=28, fill=(60, 70, 110))
    d.rounded_rectangle((x0, y - 28, yr(2027) * ease(t, 0, 0.9) + x0 * (1 - ease(t, 0, 0.9)), y + 28), radius=28, fill=PURPLE)
    for v, lab, dy in ((2004, "LICENCE 2004", 80), (2027, "NOW", -80), (2029.6, "AUG 2029", 80)):
        d.ellipse((yr(v) - 14, y - 14, yr(v) + 14, y + 14), fill=WHITE)
        put(im, text(lab, 44, WHITE, 4), yr(v), y + dy)
    put(im, chip("GOVERNMENT", BLUE, 56), yr(2029.6) - 80, y - 190, pop(t, 0.9))
    return finish(im, t, dur)


def workers(t, dur, p):
    im = canvas()
    icon = person(PURPLE, 50)
    k = ease(t, 0, max(0.8, dur - 0.5))
    for i in range(int(60 * k)):
        r, c = divmod(i, 20)
        put(im, icon, 340 + c * 65, 420 + r * 110)
    return finish(im, t, dur)


def subscribe(t, dur, p):
    im = canvas()
    d = ImageDraw.Draw(im)
    s = pop(t, 0.1)
    put(im, chip("SUBSCRIBE", RED, 100), W // 2, 520, s * (1 + 0.03 * math.sin(t * 6)))
    d.rounded_rectangle((760, 700, 1160, 820), radius=30, fill=(245, 246, 250))
    d.polygon([(820, 820), (850, 860), (880, 820)], fill=(245, 246, 250))
    d.text((960, 760), "तपाईंको विचार?", font=g.font("sub", 46), fill=DARK, anchor="mm")
    return finish(im, t, dur)


ANIMS = {f.__name__: f for f in (price_drop, years, question, sim_card, faceoff, topics, nepal_map, people,
                                 ownership, single_player, launch, old_phones, world, chain, rebrand, tower,
                                 sims_vs_people, bars, companies, tax_flow, rupees, court, hashtag, report,
                                 nta, chart, fiber, countdown, workers, subscribe)}


def frame(name: str, t: float, dur: float, params: dict) -> Image.Image:
    fn = ANIMS.get(name, question)
    return fn(t, dur, params)
