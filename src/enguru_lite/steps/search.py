"""Step 1, search: the topic becomes a PubMed query, tuned by looking at the hit count, then the papers are fetched.

The model proposes concepts (each a list of synonyms, most important concept first) and the criteria a relevant
paper must meet. Code builds the boolean query, checks MeSH headings exist, and counts hits. Too few: drop the
least important concept, or ask the model to widen; too many: ask it to narrow. The best query wins.
"""

from __future__ import annotations

import logging
import math
import re

from enguru_lite.config import Topic
from enguru_lite.llm import LLM
from enguru_lite.pubmed import PubMed

logger = logging.getLogger(__name__)

SYSTEM = "You are an expert medical librarian who designs PubMed searches."
PROMPT = """{topic}

Design a PubMed search for this topic.
- "concepts": 2 to 4 concepts, the most essential first. Each concept is ONE idea (e.g. the disease or population,
  the exposure / intervention / data, the outcome); never combine two ideas in one term ("breast cancer survival"
  is wrong: "breast cancer" and "survival" are separate concepts). Each has "terms" (3-8 short synonyms or
  spellings authors use in titles/abstracts, 1-3 words) and "mesh" (0-3 exact MeSH headings you are sure exist,
  e.g. "Breast Neoplasms").
  Prefer short, common words over long phrases: "prognosis", "survival", "deep learning" find far more than
  "survival prediction model".
- "criteria": one or two sentences saying what a paper must report to be useful for this topic.
{seeds}{feedback}
Answer as: {{"concepts": [{{"name": "...", "terms": ["..."], "mesh": ["..."]}}], "criteria": "..."}}"""

PROBE = """{topic}

These are the first titles a PubMed search returns:
{titles}

Which titles are on topic (could plausibly be useful for this research topic)?
Answer as: {{"on_topic": ["T1", "T4"]}}"""


def _check(data: dict) -> str | None:
    concepts = data.get("concepts")
    if not isinstance(concepts, list) or not 1 <= len(concepts) <= 5:
        return '"concepts" must be a list of 1-5 concepts'
    for c in concepts:
        if not isinstance(c, dict) or not isinstance(c.get("terms"), list) or not c["terms"]:
            return 'every concept needs a non-empty "terms" list'
        if not all(isinstance(t, str) and t.strip() for t in c["terms"]):
            return "terms must be non-empty strings"
    if not isinstance(data.get("criteria"), str) or len(data["criteria"]) < 10:
        return '"criteria" must be a sentence'
    return None


MAX_MESH = 300_000          # a heading on more papers than this ("Prognosis": 875k in 10 years) filters nothing


def _words(text: str) -> set[str]:
    """Word stems (first 5 letters): 'colonic' ~ 'colon', 'learning' ~ 'learn'."""
    return {w[:5] for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def checked_mesh(concepts: list[dict], pubmed: PubMed, years: int) -> list[dict]:
    """Keep a MeSH heading only if it exists, is not a catch-all, is used in one concept only, and shares a word
    with that concept's own terms (the model sometimes files 'Neoplasm Staging' under the disease)."""
    seen, out = set(), []
    for c in concepts:
        words, mesh = _words(" ".join(c["terms"])), []
        for m in c.get("mesh") or []:
            key = m.lower().strip()
            if not isinstance(m, str) or key in seen or not (_words(m) & words):
                continue
            n = pubmed.mesh_count(m, years)
            if 0 < n <= MAX_MESH:
                mesh.append(m)
                seen.add(key)
            elif n > MAX_MESH:
                logger.info("MeSH heading %r left out: on %d papers, too broad to filter", m, n)
        out.append({**c, "mesh": mesh[:3]})
    return out


def _term(t: str) -> str:
    t = " ".join(re.sub(r'["\[\]()*]', " ", t).split())
    return f'"{t}"[tiab]' if " " in t or "-" in t else f"{t}[tiab]"


def build(concepts: list[dict]) -> str:
    blocks = []
    for c in concepts:
        parts = [_term(t) for t in c["terms"] if t.strip()][:8] + [f'"{m}"[MeSH Terms]' for m in c.get("mesh", [])]
        blocks.append("(" + " OR ".join(dict.fromkeys(parts)) + ")")
    return " AND ".join(blocks)


def precision(query: str, topic: Topic, llm: LLM, pubmed: PubMed) -> tuple[float, list[str]]:
    """Share of the top 20 titles the model judges on topic, and some off-topic examples (for feedback)."""
    ids = pubmed.search(query, years=topic.years, retmax=20)["ids"]
    titles = [p["title"] for p in pubmed.fetch(ids)] if ids else []
    if not titles:
        return 0.0, []
    tags = [f"T{i}" for i in range(1, len(titles) + 1)]
    answer = llm.ask(PROBE.format(topic=topic.as_text(), titles="\n".join(f"{t}: {x}" for t, x in zip(tags, titles, strict=True))),
                     "You judge search results for relevance.",
                     lambda d: None if isinstance(d.get("on_topic"), list) else '"on_topic" must be a list')
    if answer is None:
        return 0.5, []                                   # unknown: neither reward nor punish
    hit = {str(t) for t in answer["on_topic"]} & set(tags)
    return len(hit) / len(titles), [x for t, x in zip(tags, titles, strict=True) if t not in hit][:5]


def recall(query: str, seeds: list[str], pubmed: PubMed) -> list[str]:
    """The seed papers the query finds (any year)."""
    if not seeds:
        return []
    return pubmed.search(f"({query}) AND ({' OR '.join(f'{s}[uid]' for s in seeds)})", retmax=len(seeds))["ids"]


def block_recall(concept: dict, seeds: list[str], pubmed: PubMed) -> float:
    """Share of the seed papers one concept matches on its own."""
    return len(recall(build([concept]), seeds, pubmed)) / len(seeds)


def plan_query(topic: Topic, llm: LLM, pubmed: PubMed, cfg: dict, seeds: list[str] | None = None) -> dict:
    """Propose -> count -> probe precision and recall -> revise with feedback, up to `rounds` times; keep the best.

    Recall uses your seed papers: a query that misses papers you know matter is shown their titles and revised."""
    low, high, rounds, seeds = cfg["search"]["min_hits"], cfg["search"]["max_hits"], [], seeds or []
    feedback, criteria, best = "", "", None
    seed_titles = {p["pmid"]: p["title"] for p in pubmed.fetch(seeds)} if seeds else {}

    def quality(q: dict) -> float:
        return (q["precision"] + q["recall"]) / 2 if seeds else q["precision"]

    def score(q: dict) -> tuple:
        """In the hit window first; then near it (a query 5x too broad or too narrow never wins on quality)."""
        near = low / 5 <= q["count"] <= high * 5
        return (low <= q["count"] <= high, near, quality(q), -abs(math.log(max(q["count"], 1) / ((low * high) ** 0.5))))

    for r in range(cfg["search"]["rounds"]):
        known = ("Papers known to be relevant (the search must find them):\n"
                 + "\n".join(f"- {t}" for t in seed_titles.values()) + "\n") if seed_titles else ""
        plan = llm.ask(PROMPT.format(topic=topic.as_text(), seeds=known, feedback=feedback), SYSTEM, _check)
        if plan is None:
            if best:
                break
            raise RuntimeError("The model could not design a search query. Check the model works: ./enguru check")
        criteria = criteria or plan["criteria"].strip()
        concepts = checked_mesh([{"name": str(c.get("name") or f"concept {i + 1}"),
                                  "terms": [t.strip() for t in c["terms"]], "mesh": list(c.get("mesh") or [])[:4]}
                                 for i, c in enumerate(plan["concepts"])], pubmed, topic.years)
        if seeds:                                    # a concept most known papers lack is what hides them: drop it
            share = {id(c): block_recall(c, seeds, pubmed) for c in concepts}
            kept = [c for c in concepts if share[id(c)] >= 0.5]
            if len(kept) < 2 <= len(concepts):          # never prune down to one broad concept
                best_two = sorted(concepts, key=lambda c: -share[id(c)])[:2]
                kept = [c for c in concepts if c in best_two]
            dropped = [c["name"] for c in concepts if c not in kept]
            if dropped:
                logger.info("Dropped concept(s) most seed papers do not match: %s", ", ".join(dropped))
            concepts = kept or concepts[:1]
        for k in range(len(concepts), 0, -1):        # all concepts, then without the least essential, ...
            query = build(concepts[:k])
            count = pubmed.search(query, years=topic.years)["count"]
            if count >= low or k == 1:
                break
        share, off = precision(query, topic, llm, pubmed) if count else (0.0, [])
        found = recall(query, seeds, pubmed) if count else []
        rec = len(found) / len(seeds) if seeds else 1.0
        cand = {"query": query, "count": count, "precision": round(share, 2), "recall": round(rec, 2),
                "concepts": concepts[:k]}
        rounds.append({"round": r + 1, "concepts": [c["name"] for c in concepts[:k]], "count": count,
                       "precision": cand["precision"], "recall": cand["recall"], "query": query})
        logger.info("Query try %d: %d hits, %d%% of the top titles on topic%s", r + 1, count, round(100 * share),
                    f", finds {len(found)} of {len(seeds)} seed papers" if seeds else "")
        if best is None or score(cand) > score(best):
            best = cand
        if low <= count <= high and share >= 0.6 and rec >= 0.6:
            break
        problems = []
        if rec < 0.6:
            missed = [seed_titles.get(x, x) for x in seeds if x not in found]
            problems.append(f"it misses {len(missed)} of {len(seeds)} papers known to be relevant: "
                            + "; ".join(f'"{t[:100]}"' for t in missed[:5])
                            + ". Use the words these titles use, and drop concepts they do not mention")
        if count < low:
            problems.append(f"it found only {count} papers in {topic.years} years: use more synonyms and fewer concepts")
        if count > high:
            problems.append(f"it found {count} papers: too broad, add a specific concept")
        if share < 0.6:
            problems.append(f"only {round(100 * share)}% of its top titles were on topic, e.g. "
                            + "; ".join(f'"{t[:90]}"' for t in off) + ". Make every concept precise, use MeSH headings")
        feedback = f"\nYour previous query was: {query}\nIt was rejected because " + "; and ".join(problems) + ".\n"
    if best["count"] > high * 5:                     # still far too broad: try the same words without MeSH headings
        words_only = [{**c, "mesh": []} for c in best["concepts"]]
        query = build(words_only)
        count = pubmed.search(query, years=topic.years)["count"]
        if count >= low:
            share, _ = precision(query, topic, llm, pubmed)
            found = recall(query, seeds, pubmed)
            cand = {"query": query, "count": count, "precision": round(share, 2),
                    "recall": round(len(found) / len(seeds), 2) if seeds else 1.0, "concepts": words_only}
            rounds.append({"round": "words only", "concepts": [c["name"] for c in words_only], "count": count,
                           "precision": cand["precision"], "recall": cand["recall"], "query": query})
            if score(cand) > score(best):
                best = cand
    logger.info("Query chosen: %d hits, %d%% on topic%s", best["count"], round(100 * best["precision"]),
                f", {round(100 * best['recall'])}% of seed papers found" if seeds else "")
    return {**best, "criteria": criteria, "rounds": rounds, "years": topic.years}


def seed_ids(seeds: list[str], pubmed: PubMed) -> list[str]:
    out = []
    for s in seeds:
        if s.isdigit():
            out.append(s)
        else:
            clean = s.replace('"', "")
            ids = pubmed.search(f'"{clean}"[aid]', retmax=1)["ids"]
            out += ids[:1] or []
            if not ids:
                logger.warning("Seed paper %s not found in PubMed", s)
    return out


def run(topic: Topic, llm: LLM, pubmed: PubMed, cfg: dict) -> dict:
    seeds = seed_ids(topic.seed_papers, pubmed)
    plan = plan_query(topic, llm, pubmed, cfg, seeds)
    ids = pubmed.search(plan["query"], years=topic.years, retmax=cfg["search"]["max_papers"])["ids"]
    records = pubmed.fetch(list(dict.fromkeys(seeds + ids)))
    kept, dropped = [], {"retracted": 0, "not research (editorial, letter, ...)": 0, "no abstract": 0}
    for p in records:
        p["seed"] = p["pmid"] in seeds
        if p["retracted"]:
            dropped["retracted"] += 1
        elif p["skip_type"]:
            dropped["not research (editorial, letter, ...)"] += 1
        elif len(p["abstract"]) < 200:
            dropped["no abstract"] += 1
        else:
            kept.append(p)
    for i, p in enumerate(kept, 1):
        p["id"] = f"P{i}"
    found_seeds = recall(plan["query"], seeds, pubmed)
    return {**{k: plan[k] for k in ("query", "count", "precision", "recall", "criteria", "rounds", "years")},
            "concepts": [c["name"] for c in plan["concepts"]], "fetched": len(records), "dropped": dropped,
            "seeds": {"given": seeds, "found_by_query": found_seeds}, "papers": kept}
