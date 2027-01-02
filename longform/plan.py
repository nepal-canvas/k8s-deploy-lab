"""Read a long-form script (Markdown) into chapters, spoken paragraphs and their on-screen cues.

Script format (see explained/*_script.md):
  ## 2. Chapter title (~0:40)        chapter heading (English title shown on the chapter card)
  [CUE ONE] [CUE TWO] (small: text)  on-screen cues for the NEXT spoken paragraph; "(small: ...)" is a
                                     smaller line under the last cue of that line
  Nepali paragraph ...               one spoken paragraph (what the narrator reads)
  ## Sources                         everything from here on is not spoken
"""
import re
from dataclasses import dataclass, field

NEPALI = re.compile(r"[\u0900-\u097F]")
HEADING = re.compile(r"^##\s*(\d+)\.\s*(.+?)\s*(?:\(~?[\d:]+\))?\s*$")
CUE = re.compile(r"\[([^\]]+)\]")
SMALL = re.compile(r"\(small:\s*([^)]+)\)")
WORLD = re.compile(r"world map:\s*(.+?)\s+lights up", re.I)
CHART = re.compile(r"bar chart:\s*(\S+)\s+([\d.]+)%\s+vs\s+(\S+)\s+([\d.]+)%", re.I)
COUNT_TO = re.compile(r"^(.*?)([\d.,]+)(.*?)\s*→\s*(.*?)([\d.,]+)(.*)$")
DATE = re.compile(r"^(?:[A-Z]+ \d{1,2}, )?\d{4}$")


@dataclass
class Cue:
    text: str
    small: str = ""
    kind: str = "text"      # text | date | count_to | world | nepal | chart | versus | tint | question | name
    data: dict = field(default_factory=dict)


@dataclass
class Paragraph:
    chapter: int
    title: str
    text: str
    cues: list[Cue]

    @property
    def scene(self) -> Cue | None:
        """The full-screen graphic (map or chart) for this paragraph, if any."""
        return next((c for c in self.cues if c.kind in ("world", "nepal", "chart")), None)

    @property
    def overlays(self) -> list[Cue]:
        return [c for c in self.cues if c.kind not in ("world", "nepal", "chart", "tint")]

    @property
    def tint(self) -> bool:
        return any(c.kind == "tint" for c in self.cues)


def classify(text: str, small: str = "") -> Cue:
    t = text.strip()
    if t.lower().startswith("name:"):
        who, _, role = t[5:].partition("—")
        return Cue(t, small, "name", {"name": who.strip(), "role": role.strip()})
    if m := WORLD.search(t):
        return Cue(t, small, "world", {"countries": [c.strip() for c in m.group(1).split(",")]})
    if "NEPAL MAP" in t.upper():
        return Cue(t, small, "nepal")
    if m := CHART.search(t):
        return Cue(t, small, "chart", {"a": (m.group(1), float(m.group(2))), "b": (m.group(3), float(m.group(4)))})
    if "logos" in t.lower() and " vs " in t.lower():
        return Cue(t, small, "versus")
    if t.upper() == "PURPLE CITY":
        return Cue(t, small, "tint")
    if t == "?":
        return Cue(t, small, "question")
    if DATE.match(t):
        return Cue(t, small, "date")
    if (m := COUNT_TO.match(t)) and "→" in t:
        return Cue(t, small, "count_to", {"start": m.group(1) + m.group(2) + m.group(3), "end": m.group(4) + m.group(5) + m.group(6)})
    return Cue(t, small)


def parse(script: str) -> list[Paragraph]:
    body = script.split("## Sources")[0]
    paras, pending, chapter, title = [], [], 0, ""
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
        if line.startswith("#") or not NEPALI.search(line):
            continue
        paras.append(Paragraph(chapter, title, line, pending))
        pending = []
    return paras


def sentences(text: str) -> list[str]:
    """Split a Nepali paragraph into subtitle-sized pieces (sentence ends, then long clauses)."""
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
