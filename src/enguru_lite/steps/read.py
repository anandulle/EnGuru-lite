"""Step 3, read: each chosen abstract becomes an evidence card.

The card holds the paper's main claim, its data (datasets, data types, size), methods, findings and limitations.
Every finding must come with a quote that code finds in the abstract, and a number must be in its quote; findings
that fail are dropped and counted. A dataset size not written in the abstract is removed.
"""

from __future__ import annotations

import logging

from enguru_lite.config import Topic
from enguru_lite.evidence import clip, number_in, quote_in
from enguru_lite.llm import LLM

logger = logging.getLogger(__name__)

SYSTEM = "You extract evidence from a scientific abstract. Report only what the abstract states."
PROMPT = """Topic of the review: {topic}

Abstract ({kind}):
Title: {title}
{abstract}

Extract:
- "claim": the paper's main conclusion in one sentence.
- "data_types": kinds of data used (e.g. "clinical", "H&E whole-slide images", "RNA-seq", "CT"), short labels.
- "datasets": named cohorts or databases, each {{"name": "...", "n": number of patients/samples or null}}.
- "methods": main methods or models, short labels (e.g. "Cox regression", "random forest", "deep learning").
- "findings": up to 4 key results, each {{"text": "short summary", "metric": "e.g. AUC, C-index, HR, accuracy, or null",
  "value": number or null, "quote": "the exact words from the abstract that state it"}}.
- "limitations": up to 3 limitations, stated or evident (e.g. "single centre", "no external validation").
Answer as: {{"claim": "...", "data_types": [], "datasets": [], "methods": [], "findings": [], "limitations": []}}"""


def _check(data: dict) -> str | None:
    if not isinstance(data.get("claim"), str) or len(data["claim"]) < 10:
        return '"claim" must be a sentence'
    for key in ("data_types", "datasets", "methods", "findings", "limitations"):
        if not isinstance(data.get(key, []), list):
            return f'"{key}" must be a list'
    for f in data.get("findings", []):
        if not isinstance(f, dict) or not isinstance(f.get("quote"), str):
            return 'every finding needs a "quote" string'
    return None


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _labels(items, limit=6, n=60) -> list[str]:
    return [clip(x, n) for x in items if isinstance(x, (str, int, float)) and str(x).strip()][:limit]


def clean(card: dict, abstract: str) -> dict:
    findings, dropped = [], 0
    for f in card.get("findings", [])[:4]:
        value = _num(f.get("value"))
        if not quote_in(f["quote"], abstract) or (value is not None and not number_in(value, f["quote"])):
            dropped += 1
            continue
        findings.append({"text": clip(f.get("text") or f["quote"], 300), "metric": str(f.get("metric") or "").strip()[:40]
                         if f.get("metric") not in (None, "null") else "", "value": value, "quote": clip(f["quote"], 700)})
    datasets = []
    for d in card.get("datasets", [])[:6]:
        if isinstance(d, dict) and str(d.get("name") or "").strip():
            n = _num(d.get("n"))
            datasets.append({"name": clip(d["name"], 80),
                             "n": int(n) if n and n >= 1 and float(n).is_integer() and number_in(n, abstract) else None})
    return {"claim": clip(card["claim"], 400), "data_types": _labels(card.get("data_types", [])),
            "datasets": datasets, "methods": _labels(card.get("methods", [])), "findings": findings,
            "limitations": _labels(card.get("limitations", []), 3, 200), "dropped_findings": dropped}


def run(topic: Topic, found: dict, screened: dict, llm: LLM) -> dict:
    papers = {p["id"]: p for p in found["papers"]}

    def read_one(pid: str):
        p = papers[pid]
        answer = llm.ask(PROMPT.format(topic=topic.topic, kind="review" if p["review"] else "original research",
                                       title=p["title"], abstract=p["abstract"][:5000]), SYSTEM, _check)
        return pid, (clean(answer, p["abstract"]) if answer else None)

    cards, failed = {}, []
    for pid, card in llm.map(read_one, screened["to_read"]):
        if card is None:
            failed.append(pid)
        else:
            cards[pid] = card
    dropped = sum(c["dropped_findings"] for c in cards.values())
    logger.info("Read %d abstracts (%d failed); %d findings dropped by the quote check", len(cards), len(failed), dropped)
    if not cards:
        raise RuntimeError("No abstract could be read. Check the model works: ./enguru check")
    return {"cards": cards, "failed": failed, "dropped_findings": dropped}
