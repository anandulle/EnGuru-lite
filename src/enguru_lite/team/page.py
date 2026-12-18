"""./enguru brief runs/<run>: brief.html and brief.md from the team's files and the verifier's result.

The tables (datasets, frontier, candidates) come straight from the agents' files; the hypothesis card from
candidates.json; the narrative from brief.json. Numbers are traced only to quotes the verifier accepted."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from enguru_lite import pages
from enguru_lite.team import STAGES, load
from enguru_lite.team.claims import _quotes, own_sources


def render(run: Path) -> Path | None:
    sci = run / "scientist"
    files = {s: load(sci / f"{s}.json")[0] for s in STAGES}
    v, _ = load(sci / "verify.json")
    if v is None or any(files[s] is None for s in ("datasets", "frontier", "candidates")):
        return None
    topic, _ = load(run / "topic.json")
    cand = files["candidates"] or {}
    review = files["review"] or {}
    final = cand.get("final") or {}
    by_id = {c.get("id"): c for c in cand.get("candidates", [])}
    scores = {s.get("id"): s for s in review.get("scores", [])}
    rows = sorted(by_id.values(), key=lambda c: -(scores.get(c.get("id"), {}).get("total") or 0))
    data_rows = {str(r.get("name", "")).lower(): r for r in files["datasets"].get("datasets", [])}
    used = [data_rows[str(n).lower()] for n in final.get("datasets", []) if str(n).lower() in data_rows]
    today = date.today()
    ctx = {"topic": topic or {}, "date": f"{today.day} {today:%B %Y}", "v": v, "refs": v.get("refs", {}),
           "ds": files["datasets"], "fr": files["frontier"], "cand": cand, "final": final, "rows": rows,
           "scores": scores, "review": review, "brief": files["brief"] or {}, "used": used,
           "has_summary": (run / "summary.html").exists()}
    pool = v.get("sources", []) if v.get("ok") else []    # only quotes the verifier accepted

    def own_quotes(_text: str, quotes) -> list[dict]:      # an item's numbers come from its own checked quotes
        return [x for q in _quotes(quotes) for x in pool if x["pmid"] == str(q["pmid"]) and x["quote"] == q["quote"]]
    html_env, md_env = pages.env(), pages.env(markdown=True)
    html_env.filters["tr"] = pages.tracer(own_sources(run), refs=ctx["refs"], pool=pool, item_sources=own_quotes)
    md_env.filters["tr"] = pages.plain(refs=ctx["refs"])
    for ext, e in (("html", html_env), ("md", md_env)):
        (sci / f"brief.{ext}").write_text(e.get_template(f"brief.{ext}.j2").render(**ctx), encoding="utf-8")
    return sci / "brief.html"


def brief_cmd(args) -> int:
    run = Path(args.run_dir).expanduser()
    out = render(run)
    if out is None:
        print("Nothing to draw yet: run ./enguru scientist first (or ./enguru verify to make verify.json).")
        return 1
    print(f"Brief: {out.resolve()}")
    return 0
