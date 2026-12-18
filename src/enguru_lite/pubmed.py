"""PubMed through NCBI E-utilities: search, fetch records, parse them.

Requests are POSTs, so the API key travels in the body, never in a URL that could be logged. 3 requests a second
without a key, 10 with NCBI_API_KEY; busy answers (429/5xx) are retried with a back-off.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import xml.etree.ElementTree as ET  # noqa: S405  (PubMed's own XML over https; no DTDs or entities are resolved)
from datetime import date

import httpx

logger = logging.getLogger(__name__)
BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
SKIP_TYPES = {"Editorial", "Comment", "Letter", "News", "Published Erratum", "Retraction of Publication",
              "Congress", "Retracted Publication", "Expression of Concern", "Biography", "Portrait"}
REVIEW_TYPES = {"Review", "Systematic Review", "Meta-Analysis", "Scoping Review"}


class PubMed:
    def __init__(self, api_key: str = "", email: str = "", client: httpx.Client | None = None) -> None:
        self.api_key, self.email = api_key, email
        self.delay = 0.11 if api_key else 0.34
        self.http = client or httpx.Client(timeout=60, follow_redirects=True)
        self._last, self._lock = 0.0, threading.Lock()

    def _call(self, endpoint: str, data: dict) -> httpx.Response:
        body = {"tool": "enguru-lite", **data}
        if self.api_key:
            body["api_key"] = self.api_key
        if self.email:
            body["email"] = self.email
        for attempt in range(5):
            with self._lock:                                   # NCBI's rate limit, across threads
                wait = self.delay - (time.monotonic() - self._last)
                if wait > 0:
                    time.sleep(wait)
                self._last = time.monotonic()
            try:
                resp = self.http.post(f"{BASE}/{endpoint}", data=body)
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise httpx.HTTPStatusError(f"busy ({resp.status_code})", request=resp.request, response=resp)
                resp.raise_for_status()
                return resp
            except httpx.HTTPError as exc:
                if attempt == 4:
                    raise RuntimeError(f"PubMed {endpoint} failed after 5 tries: {exc}") from exc
                time.sleep(2 * (attempt + 1))
        raise AssertionError("unreachable")

    def search(self, term: str, years: int | None = None, retmax: int = 0, since: int | None = None,
               sort: str = "relevance") -> dict:
        data = {"db": "pubmed", "term": term, "retmode": "json", "retmax": retmax, "sort": sort}
        if years:
            today = date.today()
            data.update(datetype="pdat", mindate=f"{today.year - years}/{today.month:02d}/{today.day:02d}",
                        maxdate="3000")
        elif since:
            data.update(datetype="pdat", mindate=f"{since}/01/01", maxdate="3000")
        result = self._call("esearch.fcgi", data).json().get("esearchresult") or {}
        if result.get("ERROR"):
            raise RuntimeError(f"PubMed rejected the query: {result['ERROR']}")
        return {"count": int(result.get("count") or 0), "ids": list(result.get("idlist") or [])}

    def mesh_count(self, heading: str, years: int | None = None) -> int:
        """Papers indexed with this MeSH heading (0 when the heading does not exist)."""
        heading = re.sub(r'["\[\]]', "", heading).strip()
        if not heading:
            return 0
        res = self._call("esearch.fcgi", {"db": "mesh", "term": f'"{heading}"[MeSH Terms]', "retmode": "json"})
        if int((res.json().get("esearchresult") or {}).get("count") or 0) == 0:
            return 0
        return self.search(f'"{heading}"[MeSH Terms]', years=years)["count"]

    def fetch(self, pmids: list[str], batch: int = 200) -> list[dict]:
        out: list[dict] = []
        for i in range(0, len(pmids), batch):
            out += parse(self._call("efetch.fcgi", {"db": "pubmed", "id": ",".join(pmids[i:i + batch]),
                                                    "retmode": "xml"}).text)
        order = {p: i for i, p in enumerate(pmids)}
        return sorted(out, key=lambda r: order.get(r["pmid"], len(order)))


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _pub_date(el) -> str:
    """PubMed's own style: '2020 Feb 1', '2020 Feb', '2020', or a MedlineDate such as '2019 Nov-Dec'."""
    if el is None:
        return ""
    if el.findtext("MedlineDate"):
        return " ".join(el.findtext("MedlineDate").split())
    year, month, day = ((el.findtext(k) or "").strip() for k in ("Year", "Month", "Day"))
    if month.isdigit() and 1 <= int(month) <= 12:
        month = MONTHS[int(month) - 1]
    return " ".join(x for x in (year, month[:3].title() if month else "", day.lstrip("0")) if x)


def parse(xml_text: str) -> list[dict]:
    if "<!DOCTYPE" in xml_text[:2000] and "<!ENTITY" in xml_text:
        raise RuntimeError("PubMed answer declares XML entities; refusing to parse it")
    try:
        root = ET.fromstring(xml_text)  # noqa: S314
    except ET.ParseError as exc:
        raise RuntimeError(f"PubMed returned unreadable XML: {exc}") from exc
    out = []
    for art in root.findall(".//PubmedArticle"):
        pmid = (art.findtext(".//MedlineCitation/PMID") or "").strip()
        if not pmid.isdigit():
            continue
        parts = []
        for ab in art.findall(".//Article/Abstract/AbstractText"):
            label, text = ab.get("Label"), _text(ab)
            if text:
                parts.append(f"{label.capitalize()}: {text}" if label else text)
        ids = {e.get("IdType"): (e.text or "").strip() for e in art.findall(".//PubmedData/ArticleIdList/ArticleId")}
        types = {_text(p) for p in art.findall(".//Article/PublicationTypeList/PublicationType")}
        retracted = "Retracted Publication" in types or any(
            c.get("RefType") == "RetractionIn" for c in art.findall(".//CommentsCorrectionsList/CommentsCorrections"))
        year = art.findtext(".//Article/Journal/JournalIssue/PubDate/Year")
        if not year:
            m = re.search(r"(19|20)\d\d", art.findtext(".//Article/Journal/JournalIssue/PubDate/MedlineDate") or "")
            year = m.group(0) if m else None
        authors = [a.findtext("LastName") or a.findtext("CollectiveName") or ""
                   for a in art.findall(".//Article/AuthorList/Author")]
        authors = [a.strip() for a in authors if a and a.strip()]
        first = art.find(".//Article/AuthorList/Author")
        initials = (first.findtext("Initials") or "").strip() if first is not None else ""
        out.append({
            "pmid": pmid, "doi": ids.get("doi", "").lower(),
            "title": _text(art.find(".//Article/ArticleTitle")).rstrip("."),
            "abstract": "\n".join(parts), "journal": _text(art.find(".//Article/Journal/ISOAbbreviation"))
            or _text(art.find(".//Article/Journal/Title")),
            "year": int(year) if year and year.isdigit() else None,
            "first_author": authors[0] if authors else "", "n_authors": len(authors), "initials": initials,
            "pub_date": _pub_date(art.find(".//Article/Journal/JournalIssue/PubDate")),
            "epub_date": _pub_date(art.find(".//Article/ArticleDate[@DateType='Electronic']")),
            "volume": (art.findtext(".//Article/Journal/JournalIssue/Volume") or "").strip(),
            "issue": (art.findtext(".//Article/Journal/JournalIssue/Issue") or "").strip(),
            "pages": (art.findtext(".//Article/Pagination/MedlinePgn") or "").strip(),
            "types": sorted(types), "review": bool(types & REVIEW_TYPES),
            "skip_type": sorted(types & SKIP_TYPES), "retracted": retracted,
        })
    return out


def published(p: dict) -> str:
    """'Lancet. 2020 Feb 1;395(10221):350-360. Published online 2019 Dec 20.' (Vancouver / PubMed style)."""
    where = p.get("journal") or ""
    date = p.get("pub_date") or (str(p["year"]) if p.get("year") else "")
    out = f"{where}. {date}" if where else date
    if p.get("volume"):
        out += f";{p['volume']}" + (f"({p['issue']})" if p.get("issue") else "")
    if p.get("pages"):
        out += f":{p['pages']}"
    out += "."
    if p.get("epub_date") and p.get("epub_date") != p.get("pub_date"):
        out += f" Published online {p['epub_date']}."
    return out


def cite(p: dict) -> str:
    """'Smith 2023' (or 'Smith et al. 2023')."""
    who = p.get("first_author") or "Anon."
    return f"{who}{' et al.' if p.get('n_authors', 0) > 1 else ''} {p.get('year') or 'n.d.'}"
