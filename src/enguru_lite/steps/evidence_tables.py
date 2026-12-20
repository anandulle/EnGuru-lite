"""Steps 5 and 6, data and results so far: counted by code from the evidence cards, no model involved.

Data: which datasets and data types the field uses (papers per dataset, largest size, public or not).
Results: the verified numbers per metric (how many, median, range, best) and the key findings per theme.
"""

from __future__ import annotations

import re
from collections import defaultdict
from statistics import median

from enguru_lite.evidence import setting

# Well-known open or controlled-access repositories: marked "public" in the data table.
PUBLIC = re.compile(r"\b(tcga|cptac|geo|gse\d+|seer|uk ?biobank|cbioportal|icgc|gtex|ncdb|mimic|ukb|"
                    r"cancer imaging archive|tcia|arrayexpress|ega|dbgap|nhanes|biobank|depmap|ccle|metabric|"
                    r"camelyon|panda|kaggle|zenodo|physionet|openneuro|adni|surgen|plco|nlst)\b", re.I)
METRICS = [("C-index", r"c[- ]?index|concordance|harrell"), ("AUC", r"\bauc\b|auroc|area under"),
           ("Hazard ratio", r"\bhr\b|hazard"), ("Odds ratio", r"\bor\b|odds"), ("Accuracy", r"accuracy"),
           ("Sensitivity", r"sensitivity|recall"), ("Specificity", r"specificity"), ("F1", r"\bf1\b"),
           ("Correlation", r"correlation|\br\b|spearman|pearson")]


# Words that name a role, not a dataset ("training set", "validation cohort", "not specified").
_ROLE_WORDS = (r"the|an?|our|internal|external|independent|prospective|retrospective|public|multi-?cent(?:er|re)|"
               r"single-?cent(?:er|re)|institutional|in-?house|two|three|several|multiple|training|validation|"
               r"validating|test|testing|discovery|development|derivation|replication|primary|patient|study|clinical|"
               r"hospital|local|real-world|meta|pooled")
_ROLE_NOUNS = (r"set|sets|cohorts?|datasets?|data|samples?|patients?|population|group|participants|study|studies|"
               r"not specified|unknown|n/?a|none|null")
GENERIC = re.compile(rf"^(?:(?:{_ROLE_WORDS})[\s-]+)*(?:{_ROLE_NOUNS})?$", re.I)
# Tissue, organ or sample-unit words are what was measured, not a dataset ("lymph node", "lung", "tiles").
NOT_A_DATASET = re.compile(r"^(?:(?:the|human|normal|tumou?r|primary|metastatic|colorectal|colon|rectal)\s+)*"
                           r"(?:lymph nodes?|lungs?|liver|colon|rectum|tissues?|tiles?|patches|slides?|images?|wsis?|"
                           r"specimens?|biopsies|cells?|nuclei|regions?|spots?|cores?|tmas?|organoids?|mice|xenografts?)$",
                           re.I)
ALIASES = [(re.compile(r"cancer genome atlas|\btcga\b(?![- ]?(coad|read|crc))", re.I), "TCGA"),
           (re.compile(r"gene expression omnibus|^geo$", re.I), "GEO"),
           (re.compile(r"surveillance,? epidemiology,? and end results|\bseer\b", re.I), "SEER")]


def canonical(name: str) -> str | None:
    """A dataset's usual name, or None when the name is only a role ('training cohort')."""
    name = " ".join(name.split()).strip(" .,;")
    if not name or GENERIC.match(name) or GENERIC.match(re.sub(r"\(.*?\)|\d+", "", name).strip()) \
            or NOT_A_DATASET.match(name):
        return None
    for pattern, short in ALIASES:
        if pattern.search(name):
            return short
    return name


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


_SAME_KIND = {k: "hewsi" for k in ("hewholeslideimages", "hewsi", "hewsis", "heslides", "hestainedslides", "histopathology",
              "histopathologyimages", "histopathologicalimages", "pathologicalimages", "pathologyimages",
              "wholeslideimages", "wsi", "wsis", "digitalpathology")}


def _type_key(name: str) -> str:
    key = re.sub(r"(data|profiles?)$", "", _key(name)) or _key(name)
    return _SAME_KIND.get(key, key)


def _official_sizes() -> dict[str, dict]:
    import yaml

    from enguru_lite.config import PACKAGE
    try:
        rows = yaml.safe_load((PACKAGE / "dataset_sizes.yaml").read_text(encoding="utf-8")) or []
    except OSError:
        return {}
    return {_key(r["name"]): r for r in rows if isinstance(r, dict) and r.get("name") and r.get("patients")}


def data_table(cards: dict, limit: int = 12) -> dict:
    sets: dict[str, dict] = {}
    for pid, c in cards.items():
        # One abstract giving the same n to several datasets (a pooled total) cannot say which one it belongs to.
        counts: dict = defaultdict(int)
        for d in c["datasets"]:
            if d.get("n"):
                counts[d["n"]] += 1
        for d in c["datasets"]:
            if d.get("n") and counts[d["n"]] > 1:
                d = {**d, "n": None}
            name = canonical(d["name"])
            if not name:
                continue
            row = sets.setdefault(_key(name), {"name": name, "papers": [], "max_n": None, "max_n_paper": None})
            if pid not in row["papers"]:
                row["papers"].append(pid)
            if d["n"] and (row["max_n"] or 0) < d["n"]:
                row["max_n"], row["max_n_paper"] = d["n"], pid
    rows = sorted(sets.values(), key=lambda r: (-len(r["papers"]), -(r["max_n"] or 0)))
    official = _official_sizes()
    for r in rows:
        r["public"] = bool(PUBLIC.search(r["name"]))
        ref = official.get(_key(r["name"]))
        if ref and not r["max_n"]:                      # no abstract states it: the provider's own count
            r["official_n"], r["official_source"], r["official_url"] = ref["patients"], ref["source"], ref.get("url", "")
    types: dict[str, int] = defaultdict(int)
    names: dict[str, str] = {}
    for c in cards.values():
        for t in {_type_key(t): t for t in c["data_types"]}.items():
            types[t[0]] += 1
            names.setdefault(t[0], t[1])
    sizes = [r["max_n"] for r in rows if r["max_n"]]
    return {"datasets": rows[:limit], "n_datasets": len(rows), "public": sum(r["public"] for r in rows),
            "data_types": [{"name": names[k], "papers": n} for k, n in sorted(types.items(), key=lambda x: -x[1])[:10]],
            "median_size": int(median(sizes)) if sizes else None}


def metric_name(m: str) -> str | None:
    for name, pattern in METRICS:
        if re.search(pattern, m or "", re.I):
            return name
    return None


def results_table(cards: dict, themes: list[dict]) -> dict:
    """Numbers per metric. Values the paper reports for its training set are left out of the median, range and best:
    they flatter a model and are not comparable with the validation numbers a researcher has to beat."""
    per: dict[str, list] = defaultdict(list)
    left_out = 0
    for pid, c in cards.items():
        for f in c["findings"]:
            name = metric_name(f["metric"])
            if name and f["value"] is not None:
                v = f["value"] / 100 if name in ("AUC", "C-index", "Accuracy", "Sensitivity", "Specificity") and 1 < f["value"] <= 100 else f["value"]
                if name in ("AUC", "C-index") and not 0.3 <= v <= 1:
                    continue
                where = setting(f["value"], f["quote"])
                if where == "training":
                    left_out += 1
                    continue
                per[name].append({"value": v, "paper": pid, "quote": f["quote"], "setting": where})
    lower_better = {"Hazard ratio": False, "Odds ratio": False}
    metrics = []
    for name, rows in per.items():
        values = [r["value"] for r in rows]
        valid = [r for r in rows if r["setting"] == "validation"]
        best = max(valid or rows, key=lambda r: r["value"]) if lower_better.get(name, True) else None
        lo, hi = min(rows, key=lambda r: r["value"]), max(rows, key=lambda r: r["value"])
        metrics.append({"metric": name, "n": len(rows), "median": round(median(values), 3),
                        "low": round(lo["value"], 3), "high": round(hi["value"], 3), "low_row": lo, "high_row": hi,
                        "n_validation": len(valid), "best": best, "papers": sorted({r["paper"] for r in rows})})
    metrics.sort(key=lambda m: -m["n"])
    key_findings = []
    for t in themes:
        shown = 0
        for pid in t["papers"]:
            for f in cards[pid]["findings"][:1]:
                key_findings.append({"theme": t["name"], "paper": pid, "text": f["text"], "quote": f["quote"]})
                shown += 1
            if shown >= 2:
                break
    return {"metrics": metrics[:6], "key_findings": key_findings[:12], "training_left_out": left_out,
            "verified_findings": sum(len(c["findings"]) for c in cards.values())}
