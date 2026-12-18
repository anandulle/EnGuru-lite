"""./enguru verify runs/<run> [--only STAGE]: the gate the team must pass (code, not a model)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from enguru_lite.pubmed import PubMed, cite, published
from enguru_lite.team import OWNER, STAGES, load
from enguru_lite.team import terms as terms_mod
from enguru_lite.team.checks import CHECKS
from enguru_lite.team.claims import check_claims, claims, own_sources
from enguru_lite.team.pubmed_tool import _pubmed


def verify(run: Path, only: str | None = None, pubmed: PubMed | None = None) -> dict:
    """Check the team's files; resolve every cited PMID in PubMed. Returns {ok, errors, warnings, refs}."""
    errors, warnings, cited, files = [], [], {}, {}
    for stage in [only] if only else STAGES:
        data, problem = load(run / "scientist" / f"{stage}.json")
        files[stage] = data if isinstance(data, dict) else None
        if problem:
            errors.append({"stage": stage, "owner": OWNER[stage], "msg": f"{stage}.json: {problem}"})
            continue
        try:
            e, w, pm = CHECKS[stage](data, run)
        except (AttributeError, TypeError) as exc:            # wrong shapes (a list where a dict belongs, ...)
            e, w, pm = [f"unexpected structure ({exc}); follow the output example"], [], set()
        errors += [{"stage": stage, "owner": OWNER[stage], "msg": m} for m in e]
        warnings += [{"stage": stage, "owner": OWNER[stage], "msg": m} for m in w]
        for p in pm:
            cited.setdefault(p, stage)
    terms = {}
    if files.get("datasets") and isinstance(files["datasets"].get("datasets"), list):
        e, w, terms = terms_mod.check_terms([r for r in files["datasets"]["datasets"] if isinstance(r, dict)])
        errors += [{"stage": "datasets", "owner": OWNER["datasets"], "msg": m} for m in e]
        warnings += [{"stage": "datasets", "owner": OWNER["datasets"], "msg": m} for m in w]
    cl = claims({k: v for k, v in files.items() if v})
    for c in cl:
        for q in c["quotes"]:
            cited.setdefault(str(q["pmid"]), c["stage"])
    refs, pool = {}, []
    if cited:
        pm = pubmed or _pubmed()
        try:
            found = {r["pmid"]: r for r in pm.fetch(sorted(cited))}
        except RuntimeError as exc:
            found = None
            warnings.append({"stage": "all", "owner": "conductor", "msg": f"PubMed unreachable, PMIDs not checked: {exc}"})
        if found is not None:
            for p, stage in sorted(cited.items()):
                if p not in found:
                    errors.append({"stage": stage, "owner": OWNER[stage],
                                   "msg": f"PMID {p} does not exist in PubMed: remove it or use the right PMID"})
                else:
                    r = found[p]
                    refs[p] = {"pmid": p, "cite": cite(r), "title": r["title"], "published": published(r),
                               "year": r.get("year"),
                               "authors": f"{r.get('first_author') or 'Anon.'}"
                                          f"{' ' + r['initials'] if r.get('initials') else ''}"
                                          f"{', et al' if r.get('n_authors', 0) > 1 else ''}"}
            e, w, pool = check_claims(found, cl, own_sources(run))
            errors += e
            warnings += w
    return {"ok": not errors, "sources": pool, "terms": terms, "errors": errors, "warnings": warnings, "refs": refs,
            "checked": datetime.now().isoformat(timespec="seconds")}


def verify_cmd(args) -> int:
    run = Path(args.run_dir).expanduser()
    res = verify(run, args.only)
    if not args.only:
        (run / "scientist").mkdir(exist_ok=True)
        (run / "scientist" / "verify.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    for e in res["errors"]:
        print(f"ERROR   [{e['stage']} -> {e['owner']}] {e['msg']}")
    for w in res["warnings"]:
        print(f"warning [{w['stage']}] {w['msg']}")
    print(f"{'PASS' if res['ok'] else 'FAIL'}: {len(res['errors'])} errors, {len(res['warnings'])} warnings, "
          f"{len(res['refs'])} PMIDs resolved")
    return 0 if res["ok"] else 1
