"""Step 8, hypothesis: draft several, check each against PubMed, let a critic score them, refine the best.

1. Draft: N candidate hypotheses, each from a gap, with how to test it and what result is expected.
2. Novelty: each candidate's own PubMed query is run (a tool call); the critic reads the closest titles and says
   whether it is new, partly tested or already tested.
3. Score: novelty, feasibility (with the data the field has), impact and testability, 1-5 each, with a critique.
   An "already tested" candidate cannot score above 1 on novelty. Code adds the scores up.
4. Refine: the best candidate is rewritten against its critique into the final, falsifiable hypothesis.
Every paper id and gap id the model cites is checked by code.
"""

from __future__ import annotations

import logging
import re

from enguru_lite.config import Topic
from enguru_lite.evidence import clip
from enguru_lite.llm import LLM
from enguru_lite.pubmed import PubMed

logger = logging.getLogger(__name__)
SYSTEM = "You are a principal investigator who writes precise, testable research hypotheses."
FIELDS = '''{{"statement": "one sentence: if X then Y, specific and falsifiable",
  "gap": "G1", "rationale": "2-3 sentences, citing paper ids like P3",
  "evidence": ["P3"], "data": "which datasets / data to use", "method": "how to test it (design, model, comparison)",
  "expected": "the expected result, with numbers where the literature gives a baseline",
  "falsified_if": "the result that would reject it", "pubmed_query": "a short PubMed query (3-6 words) to find prior tests"}}'''

DRAFT = """{topic}

Evidence digest:
{digest}

Gaps:
{gaps}

Write {n} different candidate hypotheses that would close these gaps (at least two different gaps). Build on the
reported results: state the baseline you must beat. If the researcher gave their own results, that is the baseline
on their data (not the literature's numbers), and the expected gain must be realistic for what the papers report.
Each candidate:
""" + FIELDS + """
Answer as: {{"candidates": [...]}}"""

NOVELTY = """Hypothesis: {statement}

The closest papers PubMed finds for "{query}" ({count} hits):
{titles}

Has this exact hypothesis already been tested? "new" = no paper tests it; "partly" = related work exists but not
this test; "tested" = a paper above already tests essentially this.
Answer as: {{"verdict": "new|partly|tested", "why": "one sentence, naming the paper if tested"}}"""

SCORE = """{topic}

Data available in the field: {data}

Candidate hypotheses:
{candidates}

Act as a strict reviewer. Score every candidate from 1 (poor) to 5 (excellent) on novelty, feasibility (can it be
tested with available data and normal resources), impact (would the answer change practice or the field) and
testability (clear, falsifiable result). Give a 1-2 sentence critique saying what to improve.
Answer as: {{"scores": [{{"id": "H1", "novelty": 3, "feasibility": 4, "impact": 4, "testability": 5, "critique": "..."}}]}}"""

REFINE = """{topic}

Evidence digest:
{digest}

Chosen hypothesis:
{candidate}

Reviewer's critique: {critique}
Novelty check: {novelty}

Rewrite it as the final hypothesis, fixing the critique: specific, falsifiable, with the baseline to beat and the
expected effect size. When the researcher gave their own results, use those as the baseline on the same cohort
and endpoint, and keep the expected gain realistic. Keep the citations correct. Also give "next_steps": 3 concrete first steps.
Answer as: """ + FIELDS[:-2] + ''', "next_steps": ["...", "...", "..."]}}'''


def _problem(c, ids: set[str], gap_ids: set[str]) -> str | None:
    if not isinstance(c, dict) or not all(isinstance(c.get(k), str) and c[k].strip()
                                          for k in ("statement", "method", "expected", "falsified_if")):
        return 'every hypothesis needs "statement", "method", "expected" and "falsified_if" text'
    if str(c.get("gap")) not in gap_ids:
        return f'"gap" must be one of {sorted(gap_ids)}'
    if not {str(e) for e in c.get("evidence") or []} & ids:
        return '"evidence" must list paper ids from the digest (e.g. P3)'
    return None


def _cand_check(ids: set[str], gap_ids: set[str], n: int | None):
    """Drafts: at least 2 valid candidates (invalid ones are dropped by code). Final: it must be valid."""
    def check(data: dict) -> str | None:
        if n:
            items = data.get("candidates")
            if not isinstance(items, list):
                return 'need a "candidates" list'
            problems = [_problem(c, ids, gap_ids) for c in items]
            if sum(p is None for p in problems) >= 2:
                return None
            return next((p for p in problems if p), "need at least 2 candidates")
        if not (isinstance(data.get("next_steps"), list) and data["next_steps"]):
            return 'need "next_steps", a list of 3 steps'
        return _problem(data, ids, gap_ids)
    return check


def _tidy(c: dict, ids: set[str]) -> dict:
    out = {k: clip(c.get(k), 900) for k in
           ("statement", "gap", "rationale", "data", "method", "expected", "falsified_if", "pubmed_query")}
    out["evidence"] = [e for e in dict.fromkeys(str(x) for x in c.get("evidence") or []) if e in ids]
    out["unchecked_refs"] = sorted(set(re.findall(r"\bP\d+\b", out["rationale"])) - ids)   # cited but not read
    if c.get("next_steps"):
        out["next_steps"] = [clip(s, 350) for s in c["next_steps"][:4] if str(s).strip()]
    return out


def novelty(c: dict, pubmed: PubMed, llm: LLM) -> dict:
    query = re.sub(r"[^\w\s\-]", " ", c["pubmed_query"] or c["statement"]).strip()
    words = query.split()[:8]
    hits = {"count": 0, "ids": []}
    while words:                                   # shorten the query until PubMed finds something
        hits = pubmed.search(" ".join(words), retmax=8)
        if hits["count"]:
            break
        words = words[:-1]
    query = " ".join(words)
    closest = pubmed.fetch(hits["ids"]) if hits["ids"] else []
    titles = "\n".join(f'- PMID {p["pmid"]} ({p["year"]}): {p["title"]}' for p in closest) or "- none"
    verdict = llm.ask(NOVELTY.format(statement=c["statement"], query=query, count=hits["count"], titles=titles),
                      "You check whether a research hypothesis is new.",
                      lambda d: None if d.get("verdict") in ("new", "partly", "tested") else 'verdict must be new, partly or tested')
    return {"query": query, "count": hits["count"], "closest": [{"pmid": p["pmid"], "year": p["year"], "title": p["title"]}
                                                                for p in closest[:5]],
            "verdict": (verdict or {}).get("verdict", "unknown"), "why": clip((verdict or {}).get("why"), 400)}


def _score_check(hids: list[str]):
    def check(data: dict) -> str | None:
        got = {str(s.get("id")): s for s in data.get("scores") or [] if isinstance(s, dict)}
        for h in hids:
            s = got.get(h)
            if not s or not all(isinstance(s.get(k), (int, float)) and 1 <= s[k] <= 5
                                for k in ("novelty", "feasibility", "impact", "testability")):
                return f"every candidate ({', '.join(hids)}) needs four scores from 1 to 5"
        return None
    return check


def run(topic: Topic, gaps: dict, data: dict, llm: LLM, pubmed: PubMed, cfg: dict, read: dict) -> dict:
    ids, gap_ids, digest = set(read["cards"]), {g["id"] for g in gaps["gaps"]}, gaps["digest"]
    gap_text = "\n".join(f'{g["id"]} ({g["kind"]}): {g["title"]}. {g["missing"]} Evidence: {", ".join(g["evidence"])}'
                         for g in gaps["gaps"])
    n = cfg["hypothesis"]["candidates"]
    drafted = llm.ask(DRAFT.format(topic=topic.as_text(), digest=digest, gaps=gap_text, n=n), SYSTEM,
                      _cand_check(ids, gap_ids, n))
    if drafted is None:
        raise RuntimeError("The model could not draft hypotheses that cite the evidence. Try a larger model.")
    cands = [_tidy(c, ids) for c in drafted["candidates"] if _problem(c, ids, gap_ids) is None][:n + 1]
    for i, c in enumerate(cands, 1):
        c["id"] = f"H{i}"
    for c, nov in zip(cands, llm.map(lambda c: novelty(c, pubmed, llm), cands), strict=True):
        c["novelty"] = nov
    data_line = "; ".join(f"{d['name']} (n={d['max_n'] or '?'})" for d in data["datasets"][:8]) or "not named in abstracts"
    listing = "\n".join(f'{c["id"]}: {c["statement"]} | test: {c["method"]} | data: {c["data"]} | '
                        f'novelty check: {c["novelty"]["verdict"]} ({c["novelty"]["why"]})' for c in cands)
    scored = llm.ask(SCORE.format(topic=topic.as_text(), data=data_line, candidates=listing), SYSTEM,
                     _score_check([c["id"] for c in cands]))
    for c in cands:
        s = {str(x.get("id")): x for x in (scored or {}).get("scores", [])}.get(c["id"], {})
        c["scores"] = {k: int(s.get(k, 3)) for k in ("novelty", "feasibility", "impact", "testability")}
        if c["novelty"]["verdict"] == "tested":
            c["scores"]["novelty"] = 1
        c["total"] = sum(c["scores"].values())
        c["critique"] = clip(s.get("critique"), 600)
    cands.sort(key=lambda c: -c["total"])
    best = cands[0]
    final = llm.ask(REFINE.format(topic=topic.as_text(), digest=digest, candidate={k: best[k] for k in
                    ("statement", "gap", "rationale", "evidence", "data", "method", "expected", "falsified_if")},
                    critique=best["critique"] or "none", novelty=f'{best["novelty"]["verdict"]}: {best["novelty"]["why"]}'),
                    SYSTEM, _cand_check(ids, gap_ids, None))
    final = _tidy(final, ids) if final else {**best, "next_steps": []}
    final.update(id=best["id"], novelty=best["novelty"], scores=best["scores"], total=best["total"], critique=best["critique"])
    logger.info("Hypothesis %s chosen (score %d/20, novelty: %s)", best["id"], best["total"], best["novelty"]["verdict"])
    return {"final": final, "candidates": cands, "scored": scored is not None}
