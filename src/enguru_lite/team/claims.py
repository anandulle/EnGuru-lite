"""Quotes and numbers: every quote verbatim in its paper, every factual number inside one of its quotes."""

from __future__ import annotations

import re
from pathlib import Path

from enguru_lite import pages
from enguru_lite.evidence import numbers, quote_in, trace
from enguru_lite.pubmed import cite
from enguru_lite.team import OWNER, load
from enguru_lite.team.checks import _s


def _quotes(v) -> list[dict]:
    return [q for q in (v or []) if isinstance(q, dict) and str(q.get("pmid", "")).isdigit() and _s(q.get("quote"), 1500)]


def own_sources(run: Path) -> list[dict]:
    """The PI's own numbers (topic.json): they need no paper behind them."""
    t, _ = load(run / "topic.json")
    return pages.own_sources((t or {}).get("my_results", ""), (t or {}).get("context", ""))


def claims(files: dict) -> list[dict]:
    """Every text that states facts, with the quotes offered for it.
    scope 'item': its numbers must be in its own quotes (or the PI's numbers); 'pool': in any checked quote of the run;
    'aim': forward-looking (targets), not checked. level: error or warning."""
    out = []

    def add(stage, where, text, quotes=(), scope="item", level="error"):
        if isinstance(text, str) and text.strip():
            out.append({"stage": stage, "where": where, "text": text, "quotes": _quotes(quotes), "scope": scope,
                        "level": level})
    ds = files.get("datasets") or {}
    for i, r in enumerate(ds.get("datasets") or []):
        if r.get("size_quote"):                      # a size taken from a paper: its number must be in the quote
            q = [{"pmid": re.sub(r"\D", "", str(r.get("size_source"))), "quote": r.get("size_quote")}]
            add("datasets", f"datasets[{i}] ({r.get('name')}) size", r.get("size"), q)
    add("datasets", "summary", ds.get("summary"), scope="pool")
    fr = files.get("frontier") or {}
    for i, lv in enumerate(fr.get("levers") or []):
        for j, e in enumerate(lv.get("evidence") or []):
            add("frontier", f"levers[{i}] ({lv.get('name')}) evidence[{j}]", e.get("finding"),
                [{"pmid": e.get("pmid"), "quote": e.get("quote")}])
        lq = [{"pmid": e.get("pmid"), "quote": e.get("quote")} for e in lv.get("evidence") or []]
        add("frontier", f"levers[{i}] ({lv.get('name')}) what", lv.get("what"), lq)
        add("frontier", f"levers[{i}] ({lv.get('name')}) why_it_matters", lv.get("why_it_matters"), lq)
    add("frontier", "summary", fr.get("summary"), scope="pool")
    cd = files.get("candidates") or {}
    for i, c in enumerate([*(cd.get("candidates") or []), *([cd["final"]] if cd.get("final") else [])]):
        name = c.get("id") if i < len(cd.get("candidates") or []) else "final"
        add("candidates", f"{name} rationale", c.get("rationale"), c.get("quotes"))
        add("candidates", f"{name} why_now", c.get("why_now"), c.get("quotes"))
    rv = files.get("review") or {}
    for s in rv.get("scores") or []:
        add("review", f"scores ({s.get('id')}) verdict", s.get("verdict"), scope="pool", level="warning")
    add("review", "summary", rv.get("summary"), scope="pool", level="warning")
    br = files.get("brief") or {}
    for k in ("known", "contested", "gaps"):
        for i, it in enumerate(br.get(k) or []):
            add("brief", f"{k}[{i}]", " ".join(str(it.get(x) or "") for x in ("text", "title", "why")), it.get("quotes"))
    for k in ("bottom_line", "data_take", "frontier_take", "confidence"):
        add("brief", k, br.get(k), scope="pool")
    return out


def check_claims(found: dict, cl: list[dict], own: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Quotes must be verbatim in their paper's title or abstract; numbers must be in a quote (or the PI's numbers).
    Returns (errors, warnings, the checked quotes as popup sources)."""
    errors, warnings, pool = [], [], []
    for c in cl:
        good = []
        for q in c["quotes"]:
            r = found.get(str(q["pmid"]))
            text = f"{r['title']}. {r.get('abstract') or ''}" if r else ""
            if r is None:
                continue                                  # unknown PMIDs are reported once, elsewhere
            if quote_in(q["quote"], text):
                src = {"label": cite(r), "quote": q["quote"], "pmid": str(q["pmid"])}
                good.append(src)
                pool.append(src)
            else:
                errors.append({"stage": c["stage"], "owner": OWNER[c["stage"]],
                               "msg": f"{c['where']}: the quote for PMID {q['pmid']} is not verbatim in its title or "
                                      f"abstract (copy the exact words): \"{q['quote'][:90]}\""})
        c["good"] = good
    for c in cl:
        sources = [*c["good"], *own] if c["scope"] == "item" else [*pool, *own]
        missing = [raw for raw, v in numbers(c["text"]) if trace(v, sources) is None]
        if missing:
            how = ("add the abstract's exact words that state it to this item's quotes"
                   if c["scope"] == "item" else "state it where it is quoted first, or drop it")
            rec = {"stage": c["stage"], "owner": OWNER[c["stage"]],
                   "msg": f"{c['where']}: number(s) {', '.join(missing)} not found in a checked quote: {how}"}
            (errors if c["level"] == "error" else warnings).append(rec)
    return errors, warnings, pool
