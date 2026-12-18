"""Re-read licence pages: the curator's quoted terms must be on the provider's page, verbatim.

URLs come from an agent, so only public https hosts are fetched, and every redirect hop is checked again."""

from __future__ import annotations

import re

from enguru_lite.evidence import quote_in


def _public_https(url: str) -> bool:
    """Only public https hosts (no localhost or private networks): the URLs come from an agent."""
    import ipaddress
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.scheme != "https" or not u.hostname:
        return False
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, 443)}
    except OSError:
        return False
    return all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


def page_text(url: str, client=None) -> str | None:
    """The visible text of a public https page (None when it cannot be read: script-only pages, errors, too large)."""
    import html as htmlmod

    import httpx
    try:
        http = client or httpx.Client(timeout=20, follow_redirects=False, headers={"User-Agent": "enguru-lite verifier"})
        for _ in range(6):                       # follow redirects by hand: every hop must be a public https host
            if not _public_https(url):
                return None
            r = http.get(url)
            if r.is_redirect and r.headers.get("location"):
                url = str(r.url.join(r.headers["location"]))
                continue
            break
        else:
            return None
        if r.status_code != 200 or len(r.content) > 5_000_000:
            return None
        body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", r.text)
        return htmlmod.unescape(re.sub(r"<[^>]+>", " ", body))
    except httpx.HTTPError:
        return None


def check_terms(rows: list[dict], fetch=None) -> tuple[list[str], list[str], dict]:
    """Re-read each verified licence page and confirm its terms_quote is there, verbatim."""
    fetch = fetch or page_text
    err, warn, status = [], [], {}
    for r in rows:
        if r.get("verified") is not True or not r.get("terms_quote"):
            continue
        text = fetch(str(r.get("licence_url", "")))
        name = str(r.get("name"))
        if text is None:
            status[name] = "unread"
            warn.append(f"'{name}': the licence page could not be re-read by code (it may need a browser); "
                        f"its terms quote is the curator's")
        elif quote_in(r["terms_quote"], text):
            status[name] = "confirmed"
        else:
            status[name] = "mismatch"
            err.append(f"'{name}': terms_quote is not on {r.get('licence_url')}: copy the page's exact sentence")
    return err, warn, status
