"""./enguru pubmed search "query" [--since YEAR] [--max N] | show PMID ...: the agents' PubMed tool.

The NCBI key is read from .env by this process; the agents never see it."""

from __future__ import annotations

import json

from enguru_lite.config import secrets
from enguru_lite.pubmed import PubMed, cite, published
from enguru_lite.team import ROOT


def _pubmed() -> PubMed:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)          # read here, by this process; never shown to the agents
    s = secrets()
    return PubMed(s["ncbi_api_key"], s["contact_email"])


def pubmed_tool(args) -> int:
    pm = _pubmed()
    if args.action == "search":
        query = " ".join(args.terms)
        res = pm.search(query, retmax=min(args.max, 50), since=args.since, sort="pub_date" if args.since else "relevance")
        recs = pm.fetch(res["ids"]) if res["ids"] else []
        print(json.dumps({"query": query, "hits": res["count"],
                          "papers": [{"pmid": r["pmid"], "date": r.get("pub_date") or r.get("year"),
                                      "journal": r["journal"], "title": r["title"],
                                      "type": "review" if r.get("review") else "article"} for r in recs]},
                         ensure_ascii=False, indent=1))
        return 0
    ids = [i for i in args.terms if i.isdigit()]
    if not ids:
        print("Give PMIDs (digits).")
        return 1
    for r in pm.fetch(ids[:20]):
        print(f"PMID {r['pmid']} | {cite(r)} | {published(r)}\n{r['title']}\n{r['abstract'] or '(no abstract)'}\n")
    return 0
