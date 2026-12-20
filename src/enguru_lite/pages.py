"""What both pages share: the template environment, PubMed links, and numbers that show their source.

Every number a page prints is traced to the sentence it comes from: hover (or tap) shows that sentence with the
number highlighted. The popups are pure CSS, so the pages keep their no-script Content-Security-Policy. Text is
always escaped first; the only markup added is built from checked ids and numbers.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from enguru_lite.config import PACKAGE
from enguru_lite.evidence import NUMBER, PMID_LIST, numbers, trace

PID = re.compile(r"\bP\d+\b")                          # first-pass paper ids (P12)
TOKEN = re.compile(rf"({PMID_LIST.pattern})|(\bP\d+\b)|{NUMBER.pattern}")
PUBMED = "https://pubmed.ncbi.nlm.nih.gov"


def env(markdown: bool = False) -> Environment:
    """Jinja: autoescape for HTML; for Markdown, neutralise '<' (viewers render raw HTML)."""
    e = Environment(loader=FileSystemLoader(PACKAGE / "templates"), trim_blocks=True, lstrip_blocks=True,
                    autoescape=select_autoescape(enabled_extensions=("html.j2",), default=False),
                    finalize=(lambda v: v.replace("<", "&lt;") if isinstance(v, str) else v) if markdown else None)
    # A dataset's own name has a capital letter or a digit (TCGA-READ, PETACC-8, Norway validation cohort);
    # an all-lowercase phrase ("colorectal cancer patients") only describes a group of patients.
    e.tests["named"] = lambda d: bool(re.search(r"[A-Z0-9]", re.sub(r"\(.*?\)", "", str((d or {}).get("name", "")))))
    e.filters["num"] = lambda v: "" if v is None else (f"{v:,}" if isinstance(v, int) else f"{v:g}")
    return e


def own_sources(my_results: str, context: str) -> list[dict]:
    """The researcher's own numbers (topic file). They need no paper behind them and match when rounded."""
    out = []
    for label, text in (("Your results (topic file)", my_results), ("Your topic file (context)", context)):
        for sent in re.split(r"(?<=[.;])\s+", text or ""):
            if numbers(sent):
                out.append({"label": label, "quote": sent.strip(), "own": True})
    return out


def pmid_link(pmid: str, refs: dict) -> str:
    r = refs.get(pmid)
    label = escape(r["cite"]) if r else f"PMID {pmid}"
    title = f' title="{escape(r["title"])}"' if r else ""
    return f'<a href="{PUBMED}/{pmid}/"{title}>{label}</a>'


def popup(raw: str, value: float, src: dict | None, aim: bool = False) -> str:
    """A number with its source on hover/focus. aim: part of a plan (a target), not a reported result."""
    if src is None and aim:
        return (f'<span class="num aim" tabindex="0">{raw}<span class="pop" role="tooltip">Part of the plan (a target, '
                f'threshold or design figure), not checked against a paper\'s abstract.</span></span>')
    if src is None:
        body = ("Not found in the quoted sentences of the papers cited here, nor in your topic file. "
                "Treat it as unverified until checked.")
        return f'<span class="num miss" tabindex="0">{raw}<span class="pop" role="tooltip">{body}</span></span>'
    quote = str(escape(src["quote"]))
    for m in NUMBER.finditer(quote):                     # highlight the number inside the quote
        if abs(float(m.group(1).replace(",", "").replace("·", ".")) - value) < 1e-9 or (
                src.get("own") and f"{value:g}" in m.group(1)):
            quote = f"{quote[:m.start()]}<mark>{m.group(0)}</mark>{quote[m.end():]}"
            break
    who = escape(src["label"])
    if src.get("pmid"):
        who = f'<a href="{PUBMED}/{src["pmid"]}/">{who}</a>'
    elif src.get("url"):
        who = f'<a href="{escape(src["url"])}" rel="noopener noreferrer">{who}</a>'
    return (f'<span class="num" tabindex="0">{raw}<span class="pop" role="tooltip"><span class="who">{who}</span>'
            f'“{quote}”</span></span>')


def tracer(own: list[dict], refs: dict | None = None, pids: dict | None = None, pool: list[dict] = (),
           item_sources: Callable[[str, object], list[dict]] | None = None):
    """The `tr` filter for HTML: {{ text|tr(arg, extra=[...], aim=False) }}.

    - 'PMID n' (or a list of them) becomes PubMed links, labelled from `refs` (pmid -> {cite, title}).
    - 'P12' becomes a link through `pids` (first-pass paper id -> {pmid, cite, title}).
    - A number is traced, in order: to the item's own sources (`extra`, plus item_sources(text, arg)), to `pool` (every
      checked quote of the page), and to the researcher's own numbers. A plan (aim=True) is traced to the researcher's
      numbers first, then its own sources only, so a target never borrows a look-alike number from an unrelated paper.
    """
    refs, pids = refs or {}, pids or {}

    def f(text, arg=None, extra=None, aim=False):
        text = str(escape(text or "")).replace("&#39;", "'")
        mine = [*(extra or []), *(item_sources(text, arg) if item_sources else [])]
        sources = [*own, *mine] if aim else [*mine, *pool, *own]    # a plan speaks of the researcher's baseline

        def sub(m):
            if m.group(1):
                return ", ".join(pmid_link(i, refs) for i in re.findall(r"\d{5,9}", m.group(1)))
            if m.group(2):
                r = pids.get(m.group(2))
                if not r or not str(r["pmid"]).isdigit():
                    return m.group(2)
                return f'<a href="{PUBMED}/{r["pmid"]}/" title="{escape(r["title"])}">{escape(r["cite"])}</a>'
            hit = numbers(m.group(0))
            return popup(m.group(0), hit[0][1], trace(hit[0][1], sources), aim) if hit else m.group(0)
        return Markup(TOKEN.sub(sub, text))  # noqa: S704  (escaped first; only checked ids and numbers wrapped)
    return f


def plain(refs: dict | None = None, pids: dict | None = None):
    """The `tr` filter for Markdown: citations as text ('Smith et al. 2023 (PMID n)'), numbers as they are."""
    refs, pids = refs or {}, pids or {}

    def one(i):
        return f"{refs[i]['cite']} (PMID {i})" if i in refs else f"PMID {i}"

    def f(text, arg=None, extra=None, aim=False):
        text = PMID_LIST.sub(lambda m: ", ".join(one(i) for i in re.findall(r"\d{5,9}", m.group(0))), text or "")
        return PID.sub(lambda m: pids[m.group(0)]["cite"] if m.group(0) in pids else m.group(0), text)
    return f
