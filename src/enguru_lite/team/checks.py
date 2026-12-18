"""Rules per team file. Each check returns (errors, warnings, cited PMIDs); messages tell the agent what to fix."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from enguru_lite.evidence import PMID_LIST, numbers
from enguru_lite.team import ROOT, load

ACCESS = {"open", "registration", "controlled", "on request", "unknown"}


YNU = {"yes", "no", "unknown"}


STRATEGIES = {"gap", "lever", "contradiction", "mechanism", "data", "failure", "transfer"}


CRITERIA = ("novelty", "rigour", "feasibility", "impact", "clarity")


def _s(v, n: int = 2000) -> bool:
    return isinstance(v, str) and 0 < len(v.strip()) <= n


def _ids(v) -> list[str]:
    return [str(x) for x in v] if isinstance(v, list) else []


def _texts_pmids(*texts: str) -> set[str]:
    return {i for t in texts if isinstance(t, str) for m in PMID_LIST.finditer(t) for i in re.findall(r"\d{5,9}", m.group(0))}


def known_datasets() -> list[dict]:
    path = ROOT / "scientist" / "known_datasets.yaml"
    if not path.exists():
        return []
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


def check_datasets(d: dict, _run: Path) -> tuple[list[str], list[str], set[str]]:
    err, warn, pm = [], [], set()
    rows = d.get("datasets")
    if not isinstance(rows, list) or len(rows) < 12:
        return ["'datasets' must list at least 12 rows: search further for every modality in the topic (imaging, "
                "omics, clinical registries) in GEO, ArrayExpress, GDC, IDC/TCIA, EBI, Zenodo, Hugging Face, "
                "consortia and challenge sites"], warn, pm
    if sum(r.get("kind") == "dataset" for r in rows if isinstance(r, dict)) < 8:
        err.append("list at least 8 datasets (kind 'dataset'), not only models and tools")
    if sum(r.get("verified") is True for r in rows if isinstance(r, dict)) < len(rows) / 2:
        err.append("fewer than half the rows have verified terms: open each provider's page (WebFetch) and read them")
    for i, r in enumerate(rows):
        at = f"datasets[{i}] ({r.get('name', '?')})"
        for k in ("name", "kind", "modality", "access", "licence", "commercial", "share_derived", "fit"):
            if not _s(r.get(k), 400):
                err.append(f"{at}: '{k}' missing or too long")
        if r.get("kind") not in {"dataset", "model", "tool"}:
            err.append(f"{at}: kind must be dataset, model or tool")
        if r.get("access") not in ACCESS:
            err.append(f"{at}: access must be one of {sorted(ACCESS)}")
        for k in ("commercial", "share_derived"):
            if r.get(k) not in YNU:
                err.append(f"{at}: {k} must be yes, no or unknown")
        lic = str(r.get("licence", ""))
        if r.get("verified") is True:
            if not str(r.get("licence_url", "")).startswith("https://"):
                err.append(f"{at}: verified rows need licence_url (https) from the provider's page")
            seeded = any(k.get("licence_url") and k["licence_url"] == r.get("licence_url") for k in known_datasets())
            if not _s(r.get("terms_quote"), 600) and not seeded:
                err.append(f"{at}: verified rows need terms_quote, the exact sentence on licence_url that states the terms")
            if not _s(r.get("checked_on"), 20):
                err.append(f"{at}: verified rows need checked_on")
        elif r.get("verified") is False:
            if lic != "Not verified":
                err.append(f"{at}: an unverified row must say licence 'Not verified', not '{lic}'")
        else:
            err.append(f"{at}: verified must be true or false")
        if re.search(r"\bNC\b|NonCommercial|non-commercial", lic, re.I) and r.get("commercial") != "no":
            err.append(f"{at}: licence '{lic}' is non-commercial, so commercial must be 'no'")
        if re.search(r"\bND\b|NoDerivatives", lic, re.I) and r.get("share_derived") != "no":
            err.append(f"{at}: licence '{lic}' forbids derivatives, so share_derived must be 'no'")
        if numbers(str(r.get("size", ""))) and not re.match(r"https://|PMID\s*\d+", str(r.get("size_source", ""))):
            err.append(f"{at}: the size '{r.get('size')}' needs size_source (the provider's https page, or 'PMID n' "
                       f"with size_quote, the abstract's exact words)")
        pm.update(_ids(r.get("pmids")))
    names = [str(r.get("name", "")).lower() for r in rows]
    for k in known_datasets():
        key = k["name"].split(" (")[0].lower()
        row = next((r for r, n in zip(rows, names, strict=True) if key in n), None)
        if row is None:
            warn.append(f"known entry '{k['name']}' (scientist/known_datasets.yaml) is not in the table")
        elif k.get("licence_url") and row.get("verified") is not True:
            err.append(f"'{row.get('name')}': its terms are already checked in scientist/known_datasets.yaml "
                       f"({k['licence']}, {k['licence_url']}): carry them over as verified, with that URL and date")
        elif row.get("licence") not in (k["licence"], "Not verified") and row.get("verified"):
            warn.append(f"'{k['name']}': licence '{row.get('licence')}' differs from the checked '{k['licence']}' "
                        f"- make sure the new source is the provider's own page")
    if not _s(d.get("summary"), 1200):
        err.append("'summary' missing or longer than 1200 characters")
    elif re.search(r"unavailable|could not (run|use|access)|not available", d["summary"], re.I):
        err.append("the summary says a tool was unavailable: the tools work. Use ./enguru pubmed and WebFetch as the "
                   "playbook shows, then finish the table")
    return err, warn, pm


def check_frontier(d: dict, run: Path) -> tuple[list[str], list[str], set[str]]:
    err, warn, pm = [], [], set()
    levers = d.get("levers")
    if not isinstance(levers, list) or not 3 <= len(levers) <= 10:
        return ["'levers' must list 3-10 levers"], warn, pm
    for i, lv in enumerate(levers):
        at = f"levers[{i}] ({lv.get('name', '?')})"
        for k in ("name", "what", "why_it_matters", "gap", "measurable_from"):
            if not _s(lv.get(k), 1200):
                err.append(f"{at}: '{k}' missing or too long")
        if lv.get("kind") not in {"biology", "method", "data", "clinical", "analogy"}:
            err.append(f"{at}: kind must be biology, method, data, clinical or analogy")
        if lv.get("maturity") not in {"established", "emerging", "speculative"}:
            err.append(f"{at}: maturity must be established, emerging or speculative")
        ev = lv.get("evidence")
        if not isinstance(ev, list) or not ev:
            err.append(f"{at}: needs at least one evidence item with a pmid")
            continue
        for e in ev:
            if not str(e.get("pmid", "")).isdigit() or not _s(e.get("finding"), 800) or not _s(e.get("quote"), 1500):
                err.append(f"{at}: each evidence item needs a pmid (digits), a finding and the abstract's exact words "
                           f"(quote)")
            else:
                pm.add(str(e["pmid"]))
    first_pass = set()
    s, _ = load(run / "search.json")
    if s:
        first_pass = {str(p.get("pmid")) for p in s.get("papers", [])}
    if len(pm - first_pass) < 2:
        err.append("at least 2 levers must rest on papers outside the first-pass search (search.json): look beyond it")
    if not _s(d.get("summary"), 1200):
        err.append("'summary' missing or longer than 1200 characters")
    return err, warn, pm


def _check_candidate(c: dict, at: str, names: set[str], final: bool = False) -> tuple[list[str], set[str]]:
    err, pm = [], set()
    for k in ("id", "statement", "rationale", "prediction", "test", "kill"):
        if not _s(c.get(k), 1500):
            err.append(f"{at}: '{k}' missing or too long")
    if c.get("strategy") not in STRATEGIES:
        err.append(f"{at}: strategy must be one of {sorted(STRATEGIES)}")
    if not re.search(r"\d", str(c.get("prediction", ""))):
        err.append(f"{at}: the prediction must be quantified (a number against the baseline)")
    ds = c.get("datasets")
    if not isinstance(ds, list) or not ds:
        err.append(f"{at}: name the datasets (as in datasets.json)")
    elif names:
        for n in ds:
            if str(n).lower() not in names:
                err.append(f"{at}: dataset '{n}' is not a row of datasets.json (use the exact name)")
    nov = c.get("novelty") or {}
    if nov.get("verdict") not in {"new", "partly new", "done before"} or not _s(nov.get("why"), 1000):
        err.append(f"{at}: novelty needs a verdict (new / partly new / done before) and why")
    if len(nov.get("queries") or []) < 2:
        err.append(f"{at}: run at least 2 novelty searches and list them in novelty.queries")
    pm.update(_ids(c.get("pmids")), _ids(nov.get("nearest")), _texts_pmids(c.get("rationale", "")))
    if final:
        if not isinstance(c.get("risks"), list) or not 2 <= len(c["risks"]) <= 5:
            err.append(f"{at}: final needs 2-4 risks with mitigations")
        if not isinstance(c.get("next_steps"), list) or len(c["next_steps"]) < 3:
            err.append(f"{at}: final needs 3 next_steps")
        for k in ("why_now", "changes"):
            if not _s(c.get(k), 1500):
                err.append(f"{at}: final needs '{k}'")
    return err, pm


def check_candidates(d: dict, run: Path) -> tuple[list[str], list[str], set[str]]:
    err, pm = [], set()
    cands = d.get("candidates")
    if not isinstance(cands, list) or len(cands) < 6:
        return ["draft at least 6 candidates"], [], pm
    ds, _ = load(run / "scientist" / "datasets.json")
    names = {str(r.get("name", "")).lower() for r in (ds or {}).get("datasets", [])}
    for i, c in enumerate(cands):
        e, p = _check_candidate(c, f"candidates[{i}] ({c.get('id', '?')})", names)
        err += e
        pm |= p
    if len({c.get("strategy") for c in cands}) < 4:
        err.append("use at least 4 different strategies")
    if (run / "scientist" / "review.json").exists() or d.get("final"):
        rv, _ = load(run / "scientist" / "review.json")
        if not d.get("final"):
            err.append("round 2: 'final' (the refined winner) is missing")
        else:
            e, p = _check_candidate(d["final"], "final", names, final=True)
            err += e
            pm |= p
            if rv and d.get("chosen") != rv.get("winner"):
                err.append(f"'chosen' ({d.get('chosen')}) must be the critic's winner ({rv.get('winner')})")
    return err, [], pm


def check_review(d: dict, run: Path) -> tuple[list[str], list[str], set[str]]:
    err, pm = [], set()
    cd, _ = load(run / "scientist" / "candidates.json")
    ids = {c.get("id") for c in (cd or {}).get("candidates", [])}
    scores = d.get("scores")
    if not isinstance(scores, list):
        return ["'scores' must be a list"], [], pm
    seen = set()
    for s in scores:
        at = f"scores ({s.get('id', '?')})"
        seen.add(s.get("id"))
        vals = [s.get(k) for k in CRITERIA]
        if not all(isinstance(v, int) and 1 <= v <= 5 for v in vals):
            err.append(f"{at}: {', '.join(CRITERIA)} must each be a whole number 1-5")
        elif s.get("total") != sum(vals):
            err.append(f"{at}: total must be the sum of the five scores ({sum(vals)})")
        if not _s(s.get("verdict"), 800):
            err.append(f"{at}: verdict missing")
        if not s.get("my_queries"):
            err.append(f"{at}: run your own novelty search and list it in my_queries")
        pm.update(_ids(s.get("nearest")))
    if ids - seen:
        err.append(f"score every candidate (missing: {', '.join(sorted(map(str, ids - seen)))})")
    win = next((s for s in scores if s.get("id") == d.get("winner")), None)
    if win is None:
        err.append("'winner' must be a scored candidate id")
    elif win.get("fatal"):
        err.append("the winner has a fatal flaw: pick another")
    if len(d.get("tournament") or []) < 2:
        err.append("compare the top three in pairs (tournament)")
    if len(d.get("demands") or []) < 3:
        err.append("write at least 3 specific demands for the refinement")
    if not _s(d.get("summary"), 1200):
        err.append("'summary' missing or longer than 1200 characters")
    return err, [], pm


def check_brief(d: dict, _run: Path) -> tuple[list[str], list[str], set[str]]:
    err, warn, pm = [], [], set()
    words = len(str(d.get("bottom_line", "")).split())
    if not words:
        err.append("'bottom_line' missing")
    elif words > 100:
        err.append(f"'bottom_line' has {words} words; keep it to 90")
    elif words > 90:
        warn.append(f"'bottom_line' has {words} words (aim for 90)")
    for k, lo, hi in (("known", 3, 5), ("contested", 1, 5), ("gaps", 3, 5)):
        items = d.get(k)
        if not isinstance(items, list) or not lo <= len(items) <= hi:
            err.append(f"'{k}' must have {lo}-{hi} items")
            continue
        for i, it in enumerate(items):
            text = it.get("text") or it.get("title")
            if not _s(text, 600):
                err.append(f"{k}[{i}]: text missing or too long")
            if k != "gaps" and not _ids(it.get("pmids")):
                err.append(f"{k}[{i}]: back it with at least one PMID")
            pm.update(_ids(it.get("pmids")), _texts_pmids(text or "", it.get("why", "")))
    for k in ("data_take", "frontier_take", "confidence"):
        if not _s(d.get(k), 1000):
            err.append(f"'{k}' missing or longer than 1000 characters")
    if not isinstance(d.get("next_steps"), list) or len(d["next_steps"]) != 3:
        err.append("'next_steps' must be exactly 3 steps")
    return err, warn, pm


CHECKS = {"datasets": check_datasets, "frontier": check_frontier, "candidates": check_candidates,
          "review": check_review, "brief": check_brief}
