"""Step 7, gaps: what is missing, each gap backed by the papers that show it.

The model sees a digest of everything so far (themes, data, results, the limitations the papers admit) and the
researcher's own results. Code keeps only gaps that cite at least one paper that was read.
"""

from __future__ import annotations

from collections import Counter

from enguru_lite.config import Topic
from enguru_lite.evidence import clip
from enguru_lite.llm import LLM

KINDS = ["data", "method", "validation", "population", "mechanism", "clinical use"]
SYSTEM = "You are a senior researcher who finds the open problems a new study could solve."
PROMPT = """{topic}

What the literature shows:
{digest}

Find the 3-5 most important gaps: things the field has not done, not shown, or not shown convincingly, that a new
study could address. Prefer gaps backed by several papers. Each gap:
{{"title": "6-12 words", "missing": "what exactly is missing (1-2 sentences)",
 "why": "why it matters (1 sentence)", "kind": one of {kinds}, "evidence": ["P3", "P8"] (papers that show the gap)}}
Answer as: {{"gaps": [...]}}"""


def digest(topic: Topic, found: dict, read: dict, lit: dict, data: dict, results: dict) -> str:
    papers = {p["id"]: p for p in found["papers"]}
    cards = read["cards"]
    out = [f"Overview: {lit['overview']}", "Themes:"]
    for t in lit["themes"]:
        out.append(f"- {t['name']} ({len(t['papers'])} papers: {', '.join(t['papers'][:8])}): {t['summary']}")
    out.append("Datasets used (papers, largest n): " + "; ".join(
        f"{d['name']} ({len(d['papers'])}, n={d['max_n'] or '?'}{', public' if d['public'] else ''})" for d in data["datasets"][:10]))
    out.append("Data types: " + ", ".join(f"{t['name']} ({t['papers']})" for t in data["data_types"]))
    out.append("Reported results: " + "; ".join(
        f"{m['metric']}: {m['n']} results, median {m['median']}, range {m['low']}-{m['high']}" for m in results["metrics"]))
    limits = Counter()
    who: dict[str, list] = {}
    for pid, c in cards.items():
        for lim in c["limitations"]:
            k = lim.lower().strip(". ")
            limits[k] += 1
            who.setdefault(k, []).append(pid)
    out.append("Limitations the papers state (times, papers): " + "; ".join(
        f"{k} ({n}: {', '.join(who[k][:5])})" for k, n in limits.most_common(25)))
    reviews = [pid for pid in cards if papers[pid]["review"]]
    if reviews:
        out.append("Reviews read: " + "; ".join(f"{pid}: {cards[pid]['claim'][:200]}" for pid in reviews))
    return "\n".join(out)


def _checker(ids: set[str]):
    def check(data: dict) -> str | None:
        gaps = data.get("gaps")
        if not isinstance(gaps, list) or not 2 <= len(gaps) <= 6:
            return 'need a "gaps" list with 3-5 gaps'
        for g in gaps:
            if not isinstance(g, dict) or not all(isinstance(g.get(k), str) and g[k].strip() for k in ("title", "missing", "why")):
                return 'every gap needs "title", "missing" and "why" text'
        backed = [g for g in gaps if {str(e) for e in g.get("evidence") or []} & ids]
        if len(backed) < 2:                       # an unbacked gap is dropped later; too few backed ones: ask again
            return 'each gap must cite paper ids from the list in "evidence" (e.g. ["P3", "P8"])'
        return None
    return check


def run(topic: Topic, found: dict, read: dict, lit: dict, data: dict, results: dict, llm: LLM) -> dict:
    ids = set(read["cards"])
    text = digest(topic, found, read, lit, data, results)
    answer = llm.ask(PROMPT.format(topic=topic.as_text(), digest=text, kinds=KINDS), SYSTEM, _checker(ids))
    if answer is None:
        raise RuntimeError("The model could not name gaps backed by the papers. Try a larger model (llm.model).")
    gaps = []
    for g in answer["gaps"]:
        evidence = [e for e in dict.fromkeys(str(x) for x in g.get("evidence") or []) if e in ids]
        if evidence:                                   # numbered after the unbacked ones are dropped
            gaps.append({"id": f"G{len(gaps) + 1}", "title": clip(g["title"], 140), "missing": clip(g["missing"], 600),
                         "why": clip(g["why"], 400), "kind": g.get("kind") if g.get("kind") in KINDS else "other",
                         "evidence": evidence})
    return {"gaps": gaps, "digest": text}
