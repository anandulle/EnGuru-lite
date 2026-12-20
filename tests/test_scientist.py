"""The scientist layer and the number tracing: the edge cases that would otherwise slip through unseen."""

import json
import re

import pytest

from enguru_lite import team
from enguru_lite.evidence import clip, numbers, setting, trace
from enguru_lite.team import launch, page, terms
from enguru_lite.team.verify import verify

ABSTRACTS = {
    "11111111": ("Tumour budding predicts survival in stage II colon cancer",
                 "High tumour budding was associated with worse disease-free survival (HR 2.51, 95% CI 1.60-3.94) "
                 "in 1,122 patients."),
    "22222222": ("Deep learning on H&E slides for colorectal cancer prognosis",
                 "The AUCs of the prediction models in the training and validation sets were 0.971 and 0.760, "
                 "respectively."),
    "33333333": ("A semi-supervised framework (TBMNet) for automatic tumour budding quantification",
                 "TBMNet reached a Dice score of 0.83 on the external test set."),
}


@pytest.fixture(autouse=True)
def no_web(monkeypatch):
    pages = {"https://example.org/terms": "Data are released under a Creative Commons Attribution 4.0 licence."}
    monkeypatch.setattr(terms, "page_text", lambda url, client=None: pages.get(url))


_real_page_text = terms.page_text


class FakePM:
    def fetch(self, pmids, batch=200):
        return [{"pmid": p, "title": ABSTRACTS[p][0], "abstract": ABSTRACTS[p][1], "journal": "J Test",
                 "year": 2025, "first_author": "Smith", "initials": "J", "n_authors": 3, "pub_date": "2025 Jan"}
                for p in pmids if p in ABSTRACTS]


# ------------------------------------------------------------------ settings, numbers, clipping

@pytest.mark.parametrize("quote,values,want", [
    ("The AUCs of the prediction models in the training and validation sets were 0.971 and 0.760, respectively.",
     [0.971, 0.760], ["training", "validation"]),
    ("The AUCs of the model for predicting 1-year OS in the training group, testing and validation group were "
     "0.765 (0.703,0.827), 0.772 (0.697,0.847) and 0.742 (0.601,0.883), respectively.",
     [0.765, 0.772, 0.742], ["training", "validation", "validation"]),
    ("LightGBM yielded AUCs of 0.996 (95% CI: 0.991-1.000, training), 0.935 (95% CI: 0.888-0.978, testing), and "
     "0.918 (95% CI: 0.861-0.967, external validation).", [0.996, 0.935, 0.918], ["training", "validation", "validation"]),
    ("AUC was 0.88 in the training set and 0.79 in the test set", [0.88, 0.79], ["training", "validation"]),
    ("C-indexes were 0.81 and 0.78 in the development and validation cohorts, respectively.", [0.81, 0.78],
     ["training", "validation"]),
    ("In the external validation cohort, the model reached an AUC of 0.81", [0.81], ["validation"]),
    ("the DLS achieved a 5-year disease-specific survival AUC of 0.70 (95% CI: 0.66-0.73)", [0.70], ["unspecified"]),
])
def test_training_and_validation_numbers_are_told_apart(quote, values, want):
    assert [setting(v, quote) for v in values] == want


def test_numbers_worth_tracing():
    got = [raw for raw, _ in numbers("H-optimus-0 C-index 0.742 vs ~0.70-0.74 in 2024 (PMID 43188268), 425 patients, "
                                     "5-fold, 3·84, 1,122 cases, 12%, G2, P13, doi 10.1000/xyz.123 &#39;")]
    assert got == ["0.742", "0.70", "0.74", "425", "3·84", "1,122", "12%"]


def test_trace_matches_percent_and_own_rounding():
    assert trace(0.88, [{"label": "x", "quote": "a sensitivity of 88% and"}])
    assert trace(0.74, [{"label": "you", "quote": "OS C-index 0.742", "own": True}])
    assert trace(0.74, [{"label": "paper", "quote": "OS C-index 0.742"}]) is None     # papers: no rounding


def test_clip_cuts_at_a_word():
    assert clip("The study did not explicitly mention external validation beyond the cohort", 60).endswith("validation…")


# ------------------------------------------------------------------ the verifier

def good_run(tmp_path):
    run = tmp_path / "run"
    (run / "scientist").mkdir(parents=True)
    (run / "topic.json").write_text(json.dumps({"topic": "Colon cancer survival models", "context": "",
                                                "my_results": "OS C-index 0.742 (TCGA-COAD)."}))
    (run / "search.json").write_text(json.dumps({"papers": [{"pmid": "22222222"}]}))
    rows = [{"name": f"Cohort {i}", "kind": "dataset", "modality": "H&E", "access": "open", "licence": "CC BY 4.0",
             "licence_url": "https://example.org/terms", "verified": True, "checked_on": "2026-12-18",
             "commercial": "yes", "share_derived": "yes", "fit": "external validation", "size": "", "terms_quote": "",
             "pmids": []} for i in range(12)]
    for r in rows:
        r["terms_quote"] = "released under a Creative Commons Attribution 4.0 licence"
    rows[0].update(name="TCGA-COAD", size="1,122 patients", size_source="PMID 11111111",
                   size_quote="in 1,122 patients")
    ds = {"datasets": rows, "not_usable": [], "summary": "Open data suffices."}
    ev = lambda p, f, q: {"pmid": p, "finding": f, "quote": q}  # noqa: E731
    fr = {"levers": [
        {"name": "Tumour budding", "kind": "biology", "what": "Small tumour cell clusters.", "gap": "G1",
         "why_it_matters": "HR 2.51 for budding.", "measurable_from": "H&E", "maturity": "established",
         "evidence": [ev("11111111", "HR 2.51 for high budding", "(HR 2.51, 95% CI 1.60-3.94)")]},
        {"name": "Automated budding", "kind": "method", "what": "TBMNet scores budding.", "gap": "G1",
         "why_it_matters": "Scalable.", "measurable_from": "H&E", "maturity": "emerging",
         "evidence": [ev("33333333", "Dice 0.83 externally", "TBMNet reached a Dice score of 0.83")]},
        {"name": "Validation", "kind": "method", "what": "External sets.", "gap": "G2", "why_it_matters": "Overfit.",
         "measurable_from": "SurGen", "maturity": "established",
         "evidence": [ev("22222222", "AUC 0.760 on validation", "were 0.971 and 0.760, respectively")]}],
        "searches": [], "summary": "Budding matters."}
    cand = lambda i, strat: {  # noqa: E731
        "id": f"H{i}", "strategy": strat, "statement": "Budding adds to stage.",
        "rationale": "Budding carries HR 2.51 (PMID 11111111).", "pmids": ["11111111"],
        "quotes": [{"pmid": "11111111", "quote": "HR 2.51, 95% CI 1.60-3.94"}],
        "datasets": ["TCGA-COAD"], "prediction": "C-index from 0.742 to >= 0.76", "test": "5-fold CV",
        "kill": "no gain", "novelty": {"queries": [{"query": "a", "hits": 1}, {"query": "b", "hits": 2}],
                                       "nearest": ["33333333"], "verdict": "new", "why": "nobody combined them"}}
    cands = [cand(i, s) for i, s in enumerate(["gap", "lever", "mechanism", "data", "failure", "transfer"], 1)]
    final = {**cands[1], "why_now": "TBMNet exists.", "risks": [{"risk": "a", "mitigation": "b"}, {"risk": "c", "mitigation": "d"}],
             "next_steps": ["one", "two", "three"], "changes": "sharper"}
    cd = {"candidates": cands, "chosen": "H2", "final": final}
    rv = {"scores": [{"id": c["id"], "novelty": 4, "rigour": 4, "feasibility": 4, "impact": 4, "clarity": 4, "total": 20,
                      "fatal": "", "verdict": "solid", "my_queries": [{"query": "x", "hits": 1}], "nearest": []}
                     for c in cands],
          "tournament": [{"a": "H1", "b": "H2", "winner": "H2", "why": "."}, {"a": "H2", "b": "H3", "winner": "H2", "why": "."}],
          "winner": "H2", "demands": ["a", "b", "c"], "summary": "H2 won."}
    br = {"bottom_line": "Budding is the lever; your 0.742 is the baseline.",
          "known": [{"text": f"Budding HR 2.51 ({i}).", "pmids": ["11111111"],
                     "quotes": [{"pmid": "11111111", "quote": "(HR 2.51, 95% CI 1.60-3.94)"}]} for i in "ab"] + [
              {"text": "Validation matters.", "pmids": ["22222222"], "quotes": []}],
          "contested": [{"text": "Whether deep features add value.", "pmids": ["22222222"], "quotes": []}],
          "gaps": [{"title": t, "why": "matters", "pmids": [], "quotes": []} for t in ("g1", "g2", "g3")],
          "data_take": "Use TCGA-COAD.", "frontier_take": "Budding.", "confidence": "Abstracts only.",
          "next_steps": ["a", "b", "c"]}
    for name, data in (("datasets", ds), ("frontier", fr), ("candidates", cd), ("review", rv), ("brief", br)):
        (run / "scientist" / f"{name}.json").write_text(json.dumps(data))
    return run


def change(run, stage, fn):
    path = run / "scientist" / f"{stage}.json"
    data = json.loads(path.read_text())
    fn(data)
    path.write_text(json.dumps(data))


def msgs(res):
    return " | ".join(e["msg"] for e in res["errors"])


def test_a_clean_run_passes(tmp_path):
    res = verify(good_run(tmp_path), pubmed=FakePM())
    assert res["ok"], msgs(res)
    assert set(res["refs"]) == {"11111111", "22222222", "33333333"}
    assert any(s["pmid"] == "11111111" for s in res["sources"])


def test_a_paraphrased_quote_fails(tmp_path):
    run = good_run(tmp_path)
    change(run, "brief", lambda d: d["known"][0]["quotes"][0].update(quote="budding doubled the risk of death"))
    assert "not verbatim" in msgs(verify(run, pubmed=FakePM()))


def test_a_number_without_a_quote_fails(tmp_path):
    run = good_run(tmp_path)
    change(run, "brief", lambda d: d["known"][2].update(text="Validation AUC was 0.93."))
    assert "0.93" in msgs(verify(run, pubmed=FakePM()))


def test_an_invented_number_in_the_bottom_line_fails(tmp_path):
    run = good_run(tmp_path)
    change(run, "brief", lambda d: d.update(bottom_line="Models reach a C-index of 0.81 externally."))
    assert "0.81" in msgs(verify(run, pubmed=FakePM()))


def test_an_unknown_pmid_fails(tmp_path):
    run = good_run(tmp_path)
    change(run, "brief", lambda d: d["contested"][0].update(pmids=["99999999"]))
    assert "PMID 99999999 does not exist" in msgs(verify(run, pubmed=FakePM()))


def test_licence_rules(tmp_path):
    run = good_run(tmp_path)
    change(run, "datasets", lambda d: d["datasets"][1].update(licence="CC BY-NC-ND 4.0", commercial="yes", share_derived="yes"))
    m = msgs(verify(run, only="datasets", pubmed=FakePM()))
    assert "commercial must be 'no'" in m and "share_derived must be 'no'" in m
    change(run, "datasets", lambda d: d["datasets"][1].update(verified=False, licence="CC BY 4.0"))
    assert "must say licence 'Not verified'" in msgs(verify(run, only="datasets", pubmed=FakePM()))
    change(run, "datasets", lambda d: d["datasets"][2].update(size="400 slides", size_source=""))
    assert "needs size_source" in msgs(verify(run, only="datasets", pubmed=FakePM()))


def test_the_scout_must_look_beyond_the_first_pass(tmp_path):
    run = good_run(tmp_path)
    (run / "search.json").write_text(json.dumps({"papers": [{"pmid": p} for p in ABSTRACTS]}))
    assert "outside the first-pass search" in msgs(verify(run, only="frontier", pubmed=FakePM()))


def test_the_winner_cannot_have_a_fatal_flaw(tmp_path):
    run = good_run(tmp_path)
    change(run, "review", lambda d: d["scores"][1].update(fatal="already done"))
    assert "fatal flaw" in msgs(verify(run, only="review", pubmed=FakePM()))


# ------------------------------------------------------------------ the page and the sandbox

def test_brief_page_has_popups_and_escapes(tmp_path):
    run = good_run(tmp_path)
    change(run, "brief", lambda d: d.update(confidence="<script>alert(1)</script> Abstracts only."))
    res = verify(run, pubmed=FakePM())
    (run / "scientist" / "verify.json").write_text(json.dumps(res))
    html = page.render(run).read_text(encoding="utf-8")
    assert "<script>" not in html and "&lt;script&gt;" in html
    pop = re.search(r'<span class="num" tabindex="0">2.51<span class="pop" role="tooltip">(.*?)</span></span>', html)
    assert pop and "<mark>2.51</mark>" in pop.group(1) and "11111111" in pop.group(1)
    assert 'class="num aim"' in html                          # the 0.76 target is marked as a target, not a fact
    assert "Content-Security-Policy" in html and "<script" not in html.lower().replace("&lt;script", "")
    assert (run / "scientist" / "brief.md").exists()


def test_team_sandbox(tmp_path):
    s = launch.team_settings(tmp_path / "run")["permissions"]
    assert any(r.startswith("Read(//") and r.endswith(".env)") for r in s["deny"])
    assert [r for r in s["allow"] if r.startswith("Edit(")] == [f"Edit(//{str((tmp_path / 'run').resolve() / 'scientist').lstrip('/')}/**)"]
    bash = [r for r in s["allow"] if r.startswith("Bash")]
    assert all(r.endswith(("pubmed:*)", "verify:*)")) or r == f"Bash(cd {team.ROOT.resolve()})" for r in bash)


def test_pmid_lists_are_ids_not_numbers():
    from enguru_lite.team.checks import _texts_pmids
    text = "shown in TCGA-COAD (PMIDs 37198691, 39398947 and 41468683; PMID: 36794267)"
    assert numbers(text) == []
    assert _texts_pmids(text) == {"37198691", "39398947", "41468683", "36794267"}


def test_licence_terms_are_re_read_from_the_page(tmp_path):
    run = good_run(tmp_path)
    change(run, "datasets", lambda d: d["datasets"][3].update(terms_quote="free for any use whatsoever"))
    res = verify(run, only="datasets", pubmed=FakePM())
    assert "terms_quote is not on" in msgs(res) and res["terms"]["Cohort 3"] == "mismatch"
    assert res["terms"]["Cohort 4"] == "confirmed"
    change(run, "datasets", lambda d: d["datasets"][3].update(licence_url="https://unreadable.example/x"))
    res = verify(run, only="datasets", pubmed=FakePM())
    assert res["terms"]["Cohort 3"] == "unread" and not any("Cohort 3" in e["msg"] for e in res["errors"])


def test_private_addresses_are_never_fetched():
    assert not terms._public_https("https://127.0.0.1/x")
    assert not terms._public_https("http://example.org/x")
    assert not terms._public_https("https://localhost/x")


def test_licence_versions_are_not_measurements():
    assert numbers("CC BY 4.0, CC BY-NC-ND 4.0, Apache-2.0, IDC v18, release 25, n = 843") == [("843", 843.0)]


def test_a_redirect_to_a_private_address_is_not_followed():
    import httpx

    def handler(request):
        if request.url.host == "example.org":
            return httpx.Response(302, headers={"location": "https://127.0.0.1/admin"})
        raise AssertionError("the private address was fetched")
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    real = terms._public_https
    try:
        terms._public_https = lambda url: "127.0.0.1" not in url
        assert _real_page_text("https://example.org/terms", client=client) is None
    finally:
        terms._public_https = real
