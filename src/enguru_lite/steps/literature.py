"""Step 4, literature: the evidence cards grouped into 3-6 themes, with a short overview.

The model sees one line per paper (id, year, claim, methods, data) and names the themes. Code keeps only paper ids
that exist, drops themes left with fewer than 2 papers, and puts unassigned papers under "Other".
"""

from __future__ import annotations

from enguru_lite.config import Topic
from enguru_lite.evidence import clip
from enguru_lite.llm import LLM

SYSTEM = "You are a senior researcher writing the literature review section of a grant proposal."
PROMPT = """{topic}

Papers read (id | year | main claim | methods | data):
{lines}

Group the papers into 3-6 themes (the main research directions), every paper in exactly one theme.
- "overview": 2-3 sentences: where the field stands on this topic.
- "themes": each {{"name": "3-6 words", "summary": "1-2 sentences: what these papers show", "papers": ["P3", ...]}}.
Answer as: {{"overview": "...", "themes": [...]}}"""


def _checker(ids: set[str]):
    def check(data: dict) -> str | None:
        themes = data.get("themes")
        if not isinstance(data.get("overview"), str) or not isinstance(themes, list) or not 2 <= len(themes) <= 8:
            return 'need an "overview" string and 2-8 "themes"'
        for t in themes:
            if not isinstance(t, dict) or not isinstance(t.get("papers"), list) or not t.get("name"):
                return 'every theme needs a "name" and a "papers" list'
        used = {str(p) for t in themes for p in t["papers"]}
        if len(used & ids) < 0.6 * len(ids):
            return "most papers are not placed in a theme; place every paper id"
        return None
    return check


def line(pid: str, card: dict, paper: dict) -> str:
    return (f'{pid} | {paper.get("year") or "?"} | {card["claim"][:220]} | {", ".join(card["methods"][:3])} | '
            f'{", ".join(card["data_types"][:3])}')


def run(topic: Topic, found: dict, read: dict, llm: LLM) -> dict:
    papers = {p["id"]: p for p in found["papers"]}
    cards = read["cards"]
    lines = "\n".join(line(pid, c, papers[pid]) for pid, c in cards.items())
    answer = llm.ask(PROMPT.format(topic=topic.as_text(), lines=lines), SYSTEM, _checker(set(cards)))
    themes, placed = [], set()
    for t in (answer or {}).get("themes", []):
        members = [p for p in dict.fromkeys(str(x) for x in t["papers"]) if p in cards and p not in placed]
        if len(members) >= 2:
            placed.update(members)
            themes.append({"name": clip(t["name"], 80), "summary": clip(t.get("summary"), 600), "papers": members})
    rest = [p for p in cards if p not in placed]
    if rest:
        themes.append({"name": "Other", "summary": "Papers that fit none of the main themes.", "papers": rest})
    themes.sort(key=lambda t: (t["name"] == "Other", -len(t["papers"])))
    overview = clip((answer or {}).get("overview"), 900)
    return {"overview": overview, "themes": themes, "llm_ok": answer is not None}
