"""Code checks on what the model says about a paper: the quote must be in the abstract, the number in the quote.

Text copied by a model differs from the source in small ways (spaces, dashes, '0·71' vs '0.71'), so both sides are
normalised. A long quote also counts when at least 90 % of it appears as one stretch (a changed last word).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−―"), "-")


def normalise(text: str) -> str:
    text = (text or "").translate(_DASHES).replace("·", ".").replace(" ", " ").replace(" ", " ")
    text = re.sub(r"\s+", " ", text.lower())
    return re.sub(r"\s*([=<>(),;:\-%])\s*", r"\1", text).strip()


def quote_in(quote: str, text: str) -> bool:
    q, t = normalise(quote), normalise(text)
    if len(q) < 8:
        return False
    if q in t:
        return True
    if len(q) < 30:
        return False
    m = SequenceMatcher(None, t, q, autojunk=False).find_longest_match(0, len(t), 0, len(q))
    return m.size >= 0.9 * len(q)


def number_in(value, text: str) -> bool:
    """The value as it is usually written ('0.71', '.71', '1,234') appears in the text."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    forms = {f"{value:g}", str(value)}
    if isinstance(value, float) and value.is_integer():
        forms.add(str(int(value)))
    if 0 < abs(value) < 1:
        forms.add(f"{value:g}".replace("0.", ".", 1))
    if abs(value) >= 1000 and float(value).is_integer():
        forms.add(f"{int(value):,}")
    t = normalise(text)
    return any(re.search(rf"(?<![\d.]){re.escape(normalise(f))}0*(?!\d)", t) for f in forms)


def clip(text, n: int) -> str:
    """Shorten at a word boundary and mark the cut with an ellipsis (never 'beyond' -> 'bey')."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= n:
        return text
    cut = text[: n - 1]
    if " " in cut[n // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:-(") + "…"


# A number worth tracing: decimals, percentages and counts above 10. Not years, small counts ("5-fold", "3 steps"),
# parts of names ("H-optimus-0", "G2", "P13") or HTML entities ("&#39;").
NUMBER = re.compile(r"(?<![\w.·#&/])(?<![A-Za-z]-)(\d{1,3}(?:,\d{3})+|\d+(?:[.·]\d+)?)(%?)(?![\w·]|\.\d)")


# 'PMID 123', 'PMIDs 123, 456 and 789', 'PMID: 123; 456'
PMID_LIST = re.compile(r"PMIDs?:?\s*\d{5,9}(?:\s*(?:,|;|and|&amp;|&)\s*\d{5,9})*", re.I)
NOT_NUMBERS = re.compile(r"(?:CC[- ]BY(?:-[A-Z]{2})*|CC0|Apache|GPL|LGPL|MPL|EPL|version|release|IDC|v)[- ]?\d+(?:\.\d+)*|"
                         r"PMIDs?:?\s*\d{5,9}(?:\s*(?:,|;|and|&amp;|&)\s*\d{5,9})*|\b10\.\d{4,9}/\S+|https?://\S+|\bdoi:\S+", re.I)   # ids, DOIs, links


def numbers(text: str) -> list[tuple[str, float]]:
    out = []
    for m in NUMBER.finditer(NOT_NUMBERS.sub(lambda x: " " * len(x.group(0)), text or "")):
        raw = m.group(1)
        v = float(raw.replace(",", "").replace("·", "."))
        is_int = "." not in raw and "·" not in raw
        if is_int and not m.group(2) and (v <= 10 or (1900 <= v <= 2035 and "," not in raw)):
            continue
        out.append((m.group(0), v))
    return out


def number_near(value: float, text: str, rounding: bool = False) -> bool:
    """number_in, plus (for the researcher's own numbers) a rounded form: 0.74 matches 0.742 when rounding."""
    if number_in(value, text):
        return True
    if 0 < value < 1 and number_in(round(value * 100, 6), text):    # 0.88 shown for '88%' (metrics are rescaled)
        return True
    if not rounding:
        return False
    digits = len(f"{value:g}".split(".")[1]) if "." in f"{value:g}" else 0
    return any(round(v, digits) == value for _, v in numbers(text) if len(f"{v:g}".split(".")[-1]) > digits)


def trace(value: float, sources: list[dict]) -> dict | None:
    """The first source whose quote states this number. Sources: {"label", "quote", "pmid"?, "own"?}."""
    for s in sources:
        if s.get("quote") and number_near(value, s["quote"], rounding=bool(s.get("own"))):
            return s
    return None


_TRAIN = re.compile(r"train|derivation|development|discovery|fitting")
_VALID = re.compile(r"valid|test|external|independent|held[- ]?out|hold[- ]?out|replication")


def _kind(segment: str) -> str | None:
    t, v = _TRAIN.search(segment), _VALID.search(segment)
    if t and v:
        return "training" if t.start() < v.start() else "validation"
    return "training" if t else "validation" if v else None


def _respectively(q: str, pos: int) -> str | None:
    """'in the training and validation sets were 0.971 and 0.760, respectively': pair settings and values by order."""
    m = re.search(r"respectively", q[pos:])
    if not m:
        return None
    clause_end = pos + m.start()
    clause_start = max(q.rfind(". ", 0, pos), q.rfind("; ", 0, pos)) + 1
    clause = q[clause_start:clause_end]
    words = list(re.finditer(rf"{_TRAIN.pattern}|{_VALID.pattern}", clause))
    if len(words) < 2:
        return None
    order = [("training" if _TRAIN.match(w.group(0)) else "validation") for w in words]
    cut = words[-1].end()                                                    # values follow the last setting word
    flat = re.sub(r"\([^)]*\)", lambda x: " " * len(x.group(0)), clause[cut:])   # drop CIs in brackets
    values = [x.start() + clause_start + cut for x in re.finditer(r"(?<![\d.])\.?\d+(?:\.\d+)?", flat)]
    if pos not in values:                       # or before them: '0.81 and 0.78 in the development and validation ...'
        lead = re.sub(r"\([^)]*\)", lambda x: " " * len(x.group(0)), clause[:words[0].start()])
        values = [x.start() + clause_start for x in re.finditer(r"(?<![\d.])\.?\d+(?:\.\d+)?", lead)]
        values = values[-len(order):]           # the last numbers before the words ('1-year' etc. come earlier)
    if pos not in values:
        return None
    i = values.index(pos)
    return order[i] if i < len(order) else None


def setting(value, quote: str) -> str:
    """'training', 'validation' or 'unspecified' for one number in its quote.

    Papers write 'AUC 0.996 (95% CI ..., training), 0.935 (..., testing)': the label in the brackets right after the
    number wins; otherwise the nearest setting word before it ('in the validation cohort, AUC 0.81'), then after it.
    """
    q = normalise(quote)
    forms = {f"{value:g}", f"{value:g}".replace("0.", ".", 1)}
    hits = [(m.start(), m.end()) for f in forms for m in re.finditer(rf"(?<![\d.]){re.escape(f)}0*(?!\d)", q)]
    if not hits:
        return "unspecified"
    start, end = min(hits)
    k = _respectively(q, start)
    if k:
        return k
    rest = q[end:]
    if rest.startswith("("):
        k = _kind(rest[: rest.find(")") + 1 if ")" in rest else 80])
        if k:
            return k
    follow = re.split(r"\d", rest, maxsplit=1)[0][:35]          # '0.79 in the test set' (up to the next number)
    k = _kind(follow)
    if k:
        return k
    before = q[max(0, start - 70):start]
    found = [(m.end(), "training") for m in _TRAIN.finditer(before)] + [(m.end(), "validation") for m in _VALID.finditer(before)]
    if found:
        return max(found)[1]
    return _kind(rest[:60]) or "unspecified"
