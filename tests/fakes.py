"""A fake model and a fake PubMed: the whole workflow runs offline, in a second, deterministically."""

from __future__ import annotations

import json
import re

ABSTRACT = ("Background: We studied {i} things. Methods: Cox regression in the TCGA-COAD cohort of 425 patients "
            "and SurGen (n = 257). Results: The model reached a C-index of 0.7{i} in external validation. "
            "Conclusion: It helps. Limitations include a single centre design without external validation in Asia.")


def paper(i: int, review: bool = False) -> dict:
    return {"pmid": str(1000 + i), "doi": "", "title": f"Paper {i} about colon survival <script>alert(1)</script>",
            "abstract": ABSTRACT.format(i=i), "journal": "J Test", "year": 2020 + i % 5, "first_author": f"Author{i}",
            "n_authors": 3, "types": ["Journal Article"], "review": review, "skip_type": [], "retracted": False}


class FakePubMed:
    def __init__(self, n: int = 12, miss_seeds: bool = False) -> None:
        self.n, self.queries, self.miss_seeds = n, [], miss_seeds

    def search(self, term, years=None, retmax=0):
        self.queries.append(term)
        if "[uid]" in term:                      # recall check: does the query find the seed papers?
            ids = re.findall(r"(\d+)\[uid\]", term)
            return {"count": len(ids), "ids": [i for i in ids if not self.miss_seeds]}
        return {"count": 120, "ids": [str(1000 + i) for i in range(1, min(retmax, self.n) + 1)]}

    def mesh_count(self, heading, years=None):
        return {"Colonic Neoplasms": 19_000, "Prognosis": 875_000}.get(heading, 0)

    def fetch(self, pmids, batch=200):
        return [paper(int(p) - 1000, review=(int(p) - 1000) % 6 == 0) for p in pmids]


class FakeBackend:
    """Answers by recognising the step from its system prompt. Can be told to misbehave once per step."""

    def __init__(self, bad_first: set[str] | None = None) -> None:
        self.bad_first, self.seen = set(bad_first or ()), set()

    def generate(self, prompt: str, system: str) -> str:
        step = next(k for k in ("librarian", "judge search", "screen", "extract", "literature review", "open problems", "is new",
                                "principal investigator", "test a connection") if k in system)
        if step in self.bad_first and step not in self.seen:
            self.seen.add(step)
            return "Sure! Here is my answer: not json"
        ids = re.findall(r"^(P\d+)\b", prompt, re.M)
        if step == "librarian":
            return json.dumps({"concepts": [{"name": "disease", "terms": ["colon cancer", "colorectal cancer"],
                                             "mesh": ["Colonic Neoplasms", "Made Up Heading"]},
                                            {"name": "outcome", "terms": ["survival", "prognosis"],
                                             "mesh": ["Prognosis", "Colonic Neoplasms"]}],
                               "criteria": "Patients with colon cancer and a survival outcome."})
        if step == "judge search":
            return json.dumps({"on_topic": re.findall(r"^(T\d+):", prompt, re.M)[:9]})
        if step == "screen":
            return json.dumps({"items": [{"id": i, "relevant": int(i[1:]) % 4 != 0, "reason": "fits"} for i in ids]})
        if step == "extract":
            i = re.search(r"C-index of 0\.7(\d+)", prompt).group(1)
            return json.dumps({"claim": "The model predicts survival better than stage.", "data_types": ["clinical"],
                               "datasets": [{"name": "TCGA-COAD", "n": 425}, {"name": "SurGen", "n": 999}],
                               "methods": ["Cox regression"],
                               "findings": [{"text": "good C-index", "metric": "C-index", "value": float(f"0.7{i}"),
                                             "quote": f"reached a C-index of 0.7{i} in external validation"},
                                            {"text": "invented", "metric": "AUC", "value": 0.99, "quote": "AUC of 0.99"}],
                               "limitations": ["single centre"]})
        if step == "literature review":
            pids = re.findall(r"^(P\d+) \|", prompt, re.M)
            half = len(pids) // 2
            return json.dumps({"overview": "The field <b>grows</b>.", "themes": [
                {"name": "Clinical models", "summary": "Stage-based.", "papers": pids[:half]},
                {"name": "Image models", "summary": "Slides.", "papers": pids[half:] + ["P999"]}]})
        pids = sorted(set(re.findall(r"\bP\d+\b", prompt)) - {"P999"})
        if step == "open problems":
            return json.dumps({"gaps": [
                {"title": "No external validation in Asia", "missing": "Nobody tested it in Asian cohorts, see " + pids[0],
                 "why": "Generalisability.", "kind": "validation", "evidence": pids[:2]},
                {"title": "Unbacked gap", "missing": "x", "why": "y", "kind": "data", "evidence": ["P999"]},
                {"title": "Image and clinical fusion", "missing": "Fusion untested.", "why": "Could add value.",
                 "kind": "method", "evidence": pids[2:4]}]})
        if step == "is new":
            return json.dumps({"verdict": "tested" if "H2-marker" in prompt else "new", "why": "No match found."})
        if step == "test a connection":
            return json.dumps({"ok": True})
        if '"scores"' in prompt:
            hs = re.findall(r"^(H\d+):", prompt, re.M)
            return json.dumps({"scores": [{"id": h, "novelty": 5, "feasibility": 4 if h == "H1" else 3, "impact": 4,
                                           "testability": 4, "critique": f"{h} needs a baseline."} for h in hs]})
        cand = {"statement": "Adding slide features raises the external C-index above 0.70.", "gap": "G1",
                "rationale": f"Clinical models plateau ({pids[0]}).", "evidence": pids[:2], "data": "TCGA-COAD, SurGen",
                "method": "Cox with and without slide features", "expected": "C-index 0.74 vs 0.70",
                "falsified_if": "No gain above 0.01", "pubmed_query": "slide features colon survival"}
        if '"candidates"' in prompt:
            second = {**cand, "statement": "H2-marker predicts survival.", "pubmed_query": "H2-marker survival", "gap": "G2"}
            return json.dumps({"candidates": [cand, second, {**cand, "statement": "Third idea.", "gap": "G1"}]})
        return json.dumps({**cand, "statement": "Final: " + cand["statement"], "next_steps": ["Extract features", "Fit", "Validate"]})
