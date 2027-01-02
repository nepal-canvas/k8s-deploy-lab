"""Read a long-form script (Markdown) into shots: one spoken line each, with its picture and on-screen words.

Script format (see explained/*_script.md):
  ## 2. Chapter title (~0:40)             chapter heading (English title shown on the chapter card)
  [BIG WORDS] (small: text)              on-screen words for the NEXT shot; "(small: ...)" goes under them;
  [name: Full Name — role]               a name card (lower third) for the next shot
  Nepali sentence ... {anim: name k=v}   one shot: what the narrator reads, then its picture:
                                           {anim: name k=v ...}            an animation (longform/anims.py)
                                           {footage: words | anim: name}   a real clip whose tags contain
                                                                           the words, else the animation
  ## Sources                             everything from here on is not spoken
"""
import re
from dataclasses import dataclass, field

NEPALI = re.compile(r"[\u0900-\u097F]")
HEADING = re.compile(r"^##\s*(\d+)\.\s*(.+?)\s*(?:\(~?[\d:]+\))?\s*$")
CUE = re.compile(r"\[([^\]]+)\]")
SMALL = re.compile(r"\(small:\s*([^)]+)\)")
VISUAL = re.compile(r"\{([^}]*)\}\s*$")
COUNT_TO = re.compile(r"^(.*?)([\d.,]+)(.*?)\s*→\s*(.*?)([\d.,]+)(.*)$")
DATE = re.compile(r"^(?:[A-Z]+ (?:\d{1,2}, )?)?\d{4}$")


@dataclass
class Cue:
    text: str
    small: str = ""
    kind: str = "text"      # text | date | count_to | name
    data: dict = field(default_factory=dict)


@dataclass
class Visual:
    anim: str = "question"
    params: dict = field(default_factory=dict)
    footage: str = ""       # tag words a real clip must carry; empty = animation only


@dataclass
class Shot:
    chapter: int
    title: str
    text: str
    cues: list[Cue]
    visual: Visual


def classify(text: str, small: str = "") -> Cue:
    t = text.strip()
    if t.lower().startswith("name:"):
        who, _, role = t[5:].partition("—")
        return Cue(t, small, "name", {"name": who.strip(), "role": role.strip()})
    if DATE.match(t):
        return Cue(t, small, "date")
    if (m := COUNT_TO.match(t)) and "→" in t:
        return Cue(t, small, "count_to", {"start": m.group(1) + m.group(2) + m.group(3),
                                          "end": m.group(4) + m.group(5) + m.group(6)})
    return Cue(t, small)


def visual(spec: str) -> Visual:
    """'anim: price_drop stage=2' or 'footage: everest | anim: tower' -> Visual."""
    v = Visual()
    for part in spec.split("|"):
        key, _, rest = part.strip().partition(":")
        words = rest.split()
        if key.strip() == "footage":
            v.footage = rest.strip()
        elif key.strip() == "anim" and words:
            v.anim = words[0]
            v.params = dict(w.split("=", 1) for w in words[1:] if "=" in w)
    return v


def parse(script: str) -> list[Shot]:
    body = script.split("## Sources")[0]
    shots, pending, chapter, title = [], [], 0, ""
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line == "---":
            continue
        if m := HEADING.match(line):
            chapter, title = int(m.group(1)), m.group(2)
            continue
        if line.startswith("["):
            small = (SMALL.search(line) or [None, ""])[1]
            found = CUE.findall(line)
            for i, c in enumerate(found):
                pending.append(classify(c, small if i == len(found) - 1 else ""))
            continue
        if line.startswith(("#", "`")) or not NEPALI.search(line) or not VISUAL.search(line):
            continue
        spec = VISUAL.search(line).group(1)
        shots.append(Shot(chapter, title, VISUAL.sub("", line).strip(), pending, visual(spec)))
        pending = []
    return shots


def sentences(text: str) -> list[str]:
    """Split a shot's words into subtitle-sized pieces (sentence ends, then long clauses)."""
    parts = [p.strip() for p in re.split(r"(?<=[।?!])\s+", text) if p.strip()]
    out = []
    for p in parts:
        if len(p) <= 90:
            out.append(p)
            continue
        chunk = ""
        for piece in re.split(r"(?<=[,—])\s+", p):
            if chunk and len(chunk) + len(piece) > 90:
                out.append(chunk.strip())
                chunk = ""
            chunk += " " + piece
        if chunk.strip():
            out.append(chunk.strip())
    return out


def spoken(shots: list[Shot]) -> str:
    """The narration text: shots in a chapter joined into one paragraph, chapters separated."""
    out, last = [], None
    for s in shots:
        if s.chapter != last and out:
            out.append("\n\n")
        elif out:
            out.append(" ")
        out.append(s.text)
        last = s.chapter
    return "".join(out)
