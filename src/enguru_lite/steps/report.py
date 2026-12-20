"""Step 9, report: one short page (summary.html) and the same as text (summary.md).

The pathway reads top to bottom: literature -> data -> results so far -> gaps -> hypothesis. Details (papers,
alternative hypotheses, how the search ran) are folded away. All text from papers and the model is escaped
(autoescape), and links go only to PubMed with numeric ids.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from enguru_lite import pages
from enguru_lite.config import Topic
from enguru_lite.pubmed import cite, published

STEP_FILES = ["topic", "search", "screen", "read", "literature", "data", "results", "gaps", "hypothesis"]


def backfill(papers: list[dict], pubmed) -> None:
    """Runs from before full dates were kept: fetch month/day, volume and pages for the cited papers (one request).
    If PubMed cannot be reached the references keep the year only."""
    missing = [p for p in papers if "pub_date" not in p]
    if not missing or pubmed is None:
        return
    try:
        fresh = {r["pmid"]: r for r in pubmed.fetch([p["pmid"] for p in missing])}
    except RuntimeError:
        return
    for p in missing:
        r = fresh.get(p["pmid"], {})
        for k in ("pub_date", "epub_date", "volume", "issue", "pages", "initials"):
            p[k] = r.get(k, "")


def context(topic: Topic, found: dict, screened: dict, read: dict, lit: dict, data: dict, results: dict,
            gaps: dict, hyp: dict, model: str, pubmed=None) -> dict:
    papers = {p["id"]: p for p in found["papers"]}
    cited = set()
    for g in gaps["gaps"]:
        cited.update(g["evidence"])
    for c in [hyp["final"], *hyp["candidates"]]:
        cited.update(c["evidence"])
    for t in lit["themes"]:
        cited.update(t["papers"][:3])
    for f in results["key_findings"]:
        cited.add(f["paper"])
    for m in results["metrics"]:
        if m.get("best"):
            cited.add(m["best"]["paper"])
    for d in data.get("datasets", []):           # the source behind each dataset size in the Data table
        if d.get("max_n_paper"):
            cited.add(d["max_n_paper"])
    backfill([papers[pid] for pid in cited if pid in papers], pubmed)
    ref = {pid: {"pid": pid, "cite": cite(papers[pid]), "pmid": papers[pid]["pmid"], "title": papers[pid]["title"],
                 "journal": papers[pid]["journal"], "year": papers[pid]["year"], "published": published(papers[pid]),
                 "authors": f'{papers[pid].get("first_author") or "Anon."}{" " + papers[pid]["initials"] if papers[pid].get("initials") else ""}'
                            f'{", et al" if papers[pid].get("n_authors", 0) > 1 else ""}'}
           for pid in cited if pid in papers}
    order = sorted(ref, key=lambda p: int(p[1:]))
    cards = read["cards"]
    paper_sources = {pid: [{"label": ref[pid]["cite"] if pid in ref else cite(papers[pid]), "quote": f["quote"],
                            "pmid": papers[pid]["pmid"]} for f in cards[pid]["findings"]]
                     for pid in cards if pid in papers}
    today = date.today()
    return {"topic": topic, "date": f"{today.day} {today:%B %Y}", "model": model, "found": found, "screened": screened,
            "read": read, "lit": lit, "data": data, "results": results, "gaps": gaps["gaps"], "hyp": hyp,
            "ref": ref, "refs": [ref[p] for p in order], "cards": cards, "papers": papers,
            "paper_sources": paper_sources, "own": pages.own_sources(topic.my_results, topic.context),
            "counts": {"hits": found["count"], "fetched": found["fetched"], "screened": len(found["papers"]),
                       "relevant": len(screened["relevant"]), "read": len(read["cards"])}}


def write(run_dir: Path, ctx: dict) -> dict:
    papers, srcs = ctx["papers"], ctx["paper_sources"]

    def cited_quotes(text: str, pids) -> list[dict]:      # a text's numbers come from the papers it cites
        return [q for pid in dict.fromkeys([*pages.PID.findall(text), *(pids or [])]) for q in srcs.get(pid, [])]
    html_env, md_env = pages.env(), pages.env(markdown=True)
    html_env.filters["tr"] = pages.tracer(ctx["own"], pids=ctx["ref"], item_sources=cited_quotes)
    html_env.filters["src"] = lambda pid, quote: {"label": cite(papers[pid]), "quote": quote,
                                                  "pmid": papers[pid]["pmid"]} if pid in papers else {}
    md_env.filters["tr"] = pages.plain(pids=ctx["ref"])
    for name, e in (("summary.html", html_env), ("summary.md", md_env)):
        (run_dir / name).write_text(e.get_template(f"{name}.j2").render(**ctx), encoding="utf-8")
    return {"html": str(run_dir / "summary.html"), "md": str(run_dir / "summary.md")}


def redraw(run_dir: Path, pubmed=None) -> dict | None:
    """Redraw the page from a finished run's saved steps, with no model calls. The data and results tables are
    recounted from the evidence cards, so newer rules (training values left out, dataset names) apply."""
    from enguru_lite.steps import evidence_tables
    if any(not (run_dir / f"{n}.json").exists() for n in STEP_FILES):
        return None
    s = {n: json.loads((run_dir / f"{n}.json").read_text(encoding="utf-8")) for n in STEP_FILES}
    t = s["topic"]
    topic = Topic(topic=t["topic"], context=t.get("context", ""), my_results=t.get("my_results", ""),
                  years=t.get("years", 10), seed_papers=t.get("seed_papers", []))
    cards = s["read"]["cards"]
    data, results = evidence_tables.data_table(cards), evidence_tables.results_table(cards, s["literature"]["themes"])
    return write(run_dir, context(topic, s["search"], s["screen"], s["read"], s["literature"], data, results,
                                  s["gaps"], s["hypothesis"], t.get("model", ""), pubmed))
