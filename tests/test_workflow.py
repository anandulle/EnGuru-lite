import json

import pytest
from fakes import FakeBackend, FakePubMed

from enguru_lite.config import ConfigError, Topic, load_settings, load_topic
from enguru_lite.evidence import number_in, quote_in
from enguru_lite.llm import LLM, parse_json
from enguru_lite.pipeline import Run


def make_run(tmp_path, backend=None, topic_text="Colon cancer survival models with slides"):
    cfg = load_settings({"search": {"max_papers": 12}, "read": {"max_papers": 8, "max_reviews": 1},
                         "hypothesis": {"candidates": 3}}, root=tmp_path)
    topic = Topic(topic=topic_text, my_results="C-index 0.74 on TCGA", seed_papers=["1003"])
    return Run(topic, cfg, tmp_path / "run", llm=LLM(backend or FakeBackend(), retries=2, concurrency=2),
               pubmed=FakePubMed())


def test_whole_workflow_runs_unattended_and_checks_the_model(tmp_path):
    run = make_run(tmp_path, FakeBackend(bad_first={"screen", "extract", "open problems"}))
    files = run.execute()
    html = open(files["html"], encoding="utf-8").read()
    found, read, gaps, hyp = (run.load(s) for s in ("search", "read", "gaps", "hypothesis"))

    assert "Colonic Neoplasms" in found["query"] and "Made Up Heading" not in found["query"]   # MeSH verified
    assert '"Prognosis"[MeSH' not in found["query"]                                       # catch-all dropped
    assert found["query"].count("Colonic Neoplasms") == 1                                  # one concept only
    assert found["precision"] == 0.75 and found["rounds"][0]["precision"] == 0.75   # 9 of 12 titles on topic
    assert found["papers"][0]["pmid"] == "1003"                                            # seed paper first
    card = next(iter(read["cards"].values()))
    assert [f["metric"] for f in card["findings"]] == ["C-index"]                         # invented AUC dropped
    assert {d["name"]: d["n"] for d in card["datasets"]} == {"TCGA-COAD": 425, "SurGen": None}   # 999 not in text
    assert read["dropped_findings"] == len(read["cards"])
    assert [g["title"] for g in gaps["gaps"]] == ["No external validation in Asia", "Image and clinical fusion"]
    assert hyp["final"]["statement"].startswith("Final:") and len(hyp["final"]["next_steps"]) == 3
    tested = next(c for c in hyp["candidates"] if c["statement"].startswith("H2-marker"))
    assert tested["novelty"]["verdict"] == "tested" and tested["scores"]["novelty"] == 1
    assert hyp["candidates"][0]["id"] == hyp["final"]["id"]                               # best score refined

    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html          # paper text escaped
    assert "<b>grows</b>" not in html                                                     # model text escaped
    assert "https://pubmed.ncbi.nlm.nih.gov/100" in html and "script-src" not in html
    assert "default-src 'none'" in html
    assert "<script" not in open(files["md"]).read()


def test_search_revises_a_query_that_misses_the_seed_papers(tmp_path):
    from fakes import FakePubMed

    from enguru_lite.steps import search
    cfg = load_settings({"search": {"max_papers": 12}}, root=tmp_path)
    topic = Topic(topic="Colon cancer survival models with slides", seed_papers=["1003"])
    llm = LLM(FakeBackend(), retries=1)
    missing = search.run(topic, llm, FakePubMed(miss_seeds=True), cfg)
    assert [r["recall"] for r in missing["rounds"]] == [0.0, 0.0, 0.0]      # kept revising, all 3 rounds
    assert missing["papers"][0]["pmid"] == "1003"                          # the seed is still read
    found = search.run(topic, llm, FakePubMed(), cfg)
    assert len(found["rounds"]) == 1 and found["recall"] == 1.0
    assert found["seeds"]["found_by_query"] == ["1003"]


def test_a_stopped_run_resumes_and_a_changed_topic_starts_fresh(tmp_path):
    run = make_run(tmp_path)
    run.execute()
    calls = run.llm.calls
    again = make_run(tmp_path)
    again.execute()
    assert again.llm.calls == 0                                    # everything reused
    changed = make_run(tmp_path, topic_text="A different question about rectal cancer")
    changed.execute()
    assert changed.llm.calls == calls                              # all steps ran again


def test_topic_file_rejects_secrets_typos_and_reads_results_file(tmp_path):
    (tmp_path / "res.md").write_text("OS C-index 0.742")
    good = tmp_path / "t.yaml"
    good.write_text("topic: Does X improve survival in colon cancer?\nmy_results_file: res.md\n")
    topic, _ = load_topic(good)
    assert "0.742" in topic.my_results
    bad = tmp_path / "b.yaml"
    bad.write_text("topic: Does X improve survival in colon cancer?\nsettings:\n  llm:\n    api_key: sk-123\n")
    with pytest.raises(ConfigError, match="secret"):
        load_settings(load_topic(bad)[1], root=tmp_path)
    typo = tmp_path / "c.yaml"
    typo.write_text("topic: Does X improve survival in colon cancer?\ntopik: x\n")
    with pytest.raises(ConfigError, match="unknown key"):
        load_topic(typo)
    with pytest.raises(ConfigError, match="unknown setting"):
        load_settings({"read": {"max_paper": 3}}, root=tmp_path)
    template = tmp_path / "tmpl.yaml"
    template.write_text("topic: Write your research question here.\n")
    with pytest.raises(ConfigError, match="template"):
        load_topic(template)
    (tmp_path / "secret.key").write_text("x")
    keyfile = tmp_path / "k.yaml"
    keyfile.write_text("topic: Does X improve survival in colon cancer?\nmy_results_file: secret.key\n")
    with pytest.raises(ConfigError, match="text file"):
        load_topic(keyfile)


def test_quote_and_number_checks():
    text = "The C-index was 0·71 (95% CI 0.65–0.77) in 1,234 patients."
    assert quote_in("C-index was 0.71 (95% CI 0.65-0.77)", text)
    assert not quote_in("C-index was 0.81", text)
    assert number_in(0.71, text) and number_in(1234, text) and not number_in(0.7, text)


def test_json_parsing_tolerates_fences_and_thinking():
    assert parse_json('<think>hmm</think>```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Here: {"a": [1, 2]} done') == {"a": [1, 2]}
    assert parse_json("no json") is None


def test_saved_steps_hold_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", "SECRET-NCBI-123")
    monkeypatch.setenv("LLM_API_KEY", "SECRET-LLM-456")
    run = make_run(tmp_path)
    run.execute()
    for f in (tmp_path / "run").iterdir():
        text = f.read_text(encoding="utf-8")
        assert "SECRET-NCBI-123" not in text and "SECRET-LLM-456" not in text, f.name
    assert json.loads((tmp_path / "run" / "topic.json").read_text())["model"] == "qwen3:8b"


def test_dataset_names_drop_roles_and_merge_aliases():
    from enguru_lite.steps.evidence_tables import canonical
    assert [canonical(n) for n in ["Training set", "external validation cohort", "not specified", "Patients",
                                   "internal test set (n=120)"]] == [None] * 5
    assert canonical("The Cancer Genome Atlas (TCGA)") == canonical("TCGA") == "TCGA"
    assert [canonical(n) for n in ["TCGA-COAD", "GSE39582", "SurGen", "QUASAR 2"]] == ["TCGA-COAD", "GSE39582", "SurGen", "QUASAR 2"]


def test_publication_dates_in_pubmed_style():
    from enguru_lite.pubmed import parse, published
    xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
      <Journal><JournalIssue><Volume>23</Volume><Issue>9</Issue><PubDate><Year>2022</Year><Month>Sep</Month></PubDate>
      </JournalIssue><ISOAbbreviation>Lancet Oncol</ISOAbbreviation></Journal><ArticleTitle>T</ArticleTitle>
      <Pagination><MedlinePgn>1221-1232</MedlinePgn></Pagination>
      <AuthorList><Author><LastName>Kleppe</LastName><Initials>A</Initials></Author></AuthorList>
      <ArticleDate DateType="Electronic"><Year>2022</Year><Month>08</Month><Day>11</Day></ArticleDate>
      </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
    p = parse(xml)[0]
    assert published(p) == "Lancet Oncol. 2022 Sep;23(9):1221-1232. Published online 2022 Aug 11."
    assert published({"journal": "J", "year": 2020}) == "J. 2020."


def test_template_labels_left_empty_are_dropped(tmp_path):
    from enguru_lite.config import _filled
    text = "Data I can use: TCGA-COAD\nCompute and time:\nMy hunch:\nAims:\n  - beat TNM\n- second\nOut of scope:\n"
    assert _filled(text) == "Data I can use: TCGA-COAD\nAims:\n  - beat TNM\n- second"
    assert _filled(None) == ""


def test_data_section_separates_downloads_requests_and_unnamed_groups():
    from enguru_lite.pages import env
    from enguru_lite.steps.evidence_tables import _type_key
    assert _type_key("clinical") == _type_key("clinical data")
    assert _type_key("H&E whole-slide images") == _type_key("histopathology") == _type_key("pathological images")
    named = env().tests["named"]
    assert named({"name": "TCGA-READ"}) and named({"name": "PETACC-8"}) and named({"name": "Norway validation cohort"})
    assert not named({"name": "colorectal cancer patients"}) and not named({"name": "colorectal cancer (CRC) patients"})


def test_a_pooled_total_is_not_given_to_each_dataset_and_official_sizes_fill_gaps():
    from enguru_lite.steps.evidence_tables import data_table
    cards = {
        "P1": {"datasets": [{"name": "PETACC-8", "n": 1996}, {"name": "TCGA", "n": 1996}], "data_types": []},
        "P2": {"datasets": [{"name": "TCGA", "n": 500}, {"name": "TCGA-READ", "n": None}], "data_types": []},
    }
    rows = {r["name"]: r for r in data_table(cards)["datasets"]}
    assert rows["PETACC-8"]["max_n"] is None                         # the pooled 1,996 belongs to neither
    assert rows["TCGA"]["max_n"] == 500 and rows["TCGA"]["max_n_paper"] == "P2"
    assert rows["TCGA-READ"]["max_n"] is None and rows["TCGA-READ"]["official_n"] == 172
    assert "Genomic Data Commons" in rows["TCGA-READ"]["official_source"]
