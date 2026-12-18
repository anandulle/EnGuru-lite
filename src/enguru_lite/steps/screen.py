"""Step 2, screen: each abstract is relevant or not, with a short reason, judged against the search criteria.

Batches of 8. A batch the model cannot answer is retried paper by paper; a paper that still fails is left out
(and counted), so one bad answer never stops the run. The papers to read are then chosen: your seed papers first,
then by PubMed relevance, with a cap on reviews.
"""

from __future__ import annotations

import logging

from enguru_lite.config import Topic
from enguru_lite.llm import LLM

logger = logging.getLogger(__name__)
BATCH = 8

SYSTEM = "You screen abstracts for a literature review. Judge relevance strictly against the criteria."
PROMPT = """{topic}
A paper is relevant when: {criteria}

Papers:
{papers}

For every paper give "relevant" (true or false) and a reason of at most 12 words.
Answer as: {{"items": [{{"id": "P1", "relevant": true, "reason": "..."}}]}}"""


def _paper(p: dict) -> str:
    kind = " [review]" if p["review"] else ""
    return f'{p["id"]}{kind}: {p["title"]}\n{p["abstract"][:900]}'


def _checker(ids: list[str]):
    def check(data: dict) -> str | None:
        items = data.get("items")
        if not isinstance(items, list):
            return '"items" must be a list'
        got = {str(i.get("id")) for i in items if isinstance(i, dict) and isinstance(i.get("relevant"), bool)}
        missing = [i for i in ids if i not in got]
        return f"these ids are missing or lack a true/false 'relevant': {missing}" if missing else None
    return check


def _screen(batch: list[dict], topic: Topic, criteria: str, llm: LLM) -> dict[str, dict]:
    ids = [p["id"] for p in batch]
    answer = llm.ask(PROMPT.format(topic=topic.as_text(), criteria=criteria,
                                   papers="\n\n".join(_paper(p) for p in batch)), SYSTEM, _checker(ids))
    if answer is not None:
        return {str(i["id"]): {"relevant": i["relevant"], "reason": str(i.get("reason") or "")[:200]}
                for i in answer["items"] if str(i.get("id")) in ids}
    if len(batch) == 1:
        return {ids[0]: {"relevant": False, "reason": "could not be screened", "failed": True}}
    out = {}
    for p in batch:                                           # one at a time: a hard abstract cannot sink the batch
        out.update(_screen([p], topic, criteria, llm))
    return out


def run(topic: Topic, found: dict, llm: LLM, cfg: dict) -> dict:
    papers = found["papers"]
    batches = [papers[i:i + BATCH] for i in range(0, len(papers), BATCH)]
    decisions: dict[str, dict] = {}
    for result in llm.map(lambda b: _screen(b, topic, found["criteria"], llm), batches):
        decisions.update(result)
    relevant = [p for p in papers if decisions.get(p["id"], {}).get("relevant") or p.get("seed")]
    ordered = [p for p in relevant if p.get("seed")] + [p for p in relevant if not p.get("seed")]
    chosen, reviews = [], 0
    for p in ordered:
        if len(chosen) >= cfg["read"]["max_papers"]:
            break
        if p["review"] and not p.get("seed"):
            if reviews >= cfg["read"]["max_reviews"]:
                continue
            reviews += 1
        chosen.append(p["id"])
    failed = sum(1 for d in decisions.values() if d.get("failed"))
    logger.info("Screened %d: %d relevant, %d to read%s", len(papers), len(relevant), len(chosen),
                f", {failed} could not be screened" if failed else "")
    return {"decisions": decisions, "relevant": [p["id"] for p in relevant], "to_read": chosen, "failed": failed}
