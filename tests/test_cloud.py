"""The cloud first pass (GitHub Actions -> Kaggle -> email): topics from a secret, nothing private in the log."""

import argparse
import json
import zipfile
from pathlib import Path

import pytest
import yaml

from enguru_lite import cloud, kaggle, kaggle_worker
from enguru_lite.config import ConfigError, load_settings, load_topic

ROOT = Path(__file__).resolve().parent.parent
QUESTION = "In stage II-III colon cancer, does a SECRET-IDEA-789 pathology model predict survival?"


def _topic_file(tmp_path, name="colon", results_file=True):
    (tmp_path / "res.md").write_text("OS C-index 0.742", encoding="utf-8")
    text = f"topic: {QUESTION}\nyears: 5\n" + ("my_results_file: res.md\n" if results_file else "")
    path = tmp_path / f"{name}.yaml"
    path.write_text(text, encoding="utf-8")
    return path


# ---- topics <-> secret ----------------------------------------------------------------------------------

def test_packed_topics_round_trip_and_inline_your_results(tmp_path):
    text = cloud.pack_topics([str(_topic_file(tmp_path)), str(_topic_file(tmp_path, "other", False))])
    packed = yaml.safe_load(text)
    assert list(packed) == ["colon", "other"]
    assert "my_results_file" not in packed["colon"] and packed["colon"]["my_results"] == "OS C-index 0.742"
    path = cloud.topic_from_secret("colon", text, tmp_path / "cloud")
    topic, _ = load_topic(path)
    assert topic.topic == QUESTION and topic.my_results == "OS C-index 0.742" and topic.years == 5


def test_pack_refuses_the_untouched_template_and_secrets(tmp_path):
    (tmp_path / "t.yaml").write_text("topic: >\n  Write your research question here.\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="template"):
        cloud.pack_topics([str(tmp_path / "t.yaml")])
    (tmp_path / "s.yaml").write_text(f"topic: {QUESTION}\nsettings:\n  llm:\n    api_key: abc\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="secret"):
        cloud.pack_topics([str(tmp_path / "s.yaml")])


def test_unknown_or_unsafe_topic_names_are_refused(tmp_path):
    text = cloud.pack_topics([str(_topic_file(tmp_path))])
    with pytest.raises(ConfigError, match="no topic 'nope'"):
        cloud.topic_from_secret("nope", text, tmp_path / "c")
    for bad in ("../etc", "a b", "", "-x"):
        with pytest.raises(ConfigError):
            cloud.topic_from_secret(bad, text, tmp_path / "c")
    with pytest.raises(ConfigError, match="empty"):
        cloud.topic_from_secret("colon", "", tmp_path / "c")


# ---- Kaggle: saved downloads attached, a quiet log ---------------------------------------------------------

class StateApi:
    user = "someone"

    def __init__(self, states):
        self.states = states

    def state(self, ref):
        if ref not in self.states:
            raise RuntimeError("404")
        return self.states[ref], ""

    def logs(self, kernel):
        raise AssertionError("quiet mode must not read the notebook's log")


def test_only_finished_caches_are_attached_to_the_notebook(tmp_path):
    cfg = load_settings({}, root=tmp_path)
    api = StateApi({"someone/scribe-cache-model": "complete", "someone/scribe-cache-wheels": "running"})
    caches = kaggle.saved_downloads(api, cfg)
    assert caches == ["someone/scribe-cache-model"]
    topic, ts = load_topic(_topic_file(tmp_path))
    _data, kernel, _tok = kaggle.prepare(tmp_path / "stage", topic, ts, cfg, tmp_path / "run", "someone", caches)
    assert json.loads((kernel / "kernel-metadata.json").read_text())["kernel_sources"] == caches


def test_quiet_follow_prints_states_only(capsys, monkeypatch):
    monkeypatch.setattr(kaggle.time, "sleep", lambda s: None)
    seq = iter(["queued", "running", "running", "complete"])

    class Api(StateApi):
        def state(self, ref):
            return next(seq), ""
    assert kaggle._follow(Api({}), "someone/k", quiet=True)[0] == "complete"
    out = capsys.readouterr().out
    assert out.split() == ["Kaggle:", "queued", "Kaggle:", "running", "Kaggle:", "complete"]


# ---- the worker uses the saved model and wheels when they fit ----------------------------------------------

MODEL = {"name": "Qwen/Qwen3-30B-A3B-GPTQ-Int4", "max_model_len": 32768, "concurrency": 6}
T4 = {"name": "Tesla T4", "mib": 15360, "cc": 7.5}


def _model_cache(root, name=MODEL["name"], size=100):
    folder = root / "scribe-cache-model"
    (folder / "model").mkdir(parents=True)
    (folder / "model" / "w.safetensors").write_bytes(b"x" * size)
    (folder / "scribe-cache.json").write_text(json.dumps({"kind": "model", "name": name,
                                                          "files": {"w.safetensors": 100}}))
    return folder


def test_worker_serves_the_saved_model_only_when_complete_and_the_same(tmp_path, monkeypatch):
    for case, kwargs, used in (("ok", {}, True), ("cut", {"size": 10}, False), ("other", {"name": "x/y"}, False)):
        root = tmp_path / case
        folder = _model_cache(root, **kwargs)
        monkeypatch.setattr(kaggle_worker, "INPUT", root)
        path = kaggle_worker.local_model(MODEL)
        assert (path == str(folder / "model")) is used, case
    cmd = kaggle_worker.vllm_command(MODEL, [T4, T4], "/kaggle/input/m/model")
    assert cmd[cmd.index("--model") + 1] == "/kaggle/input/m/model"
    assert cmd[cmd.index("--served-model-name") + 1] == MODEL["name"]       # the workflow asks by name


def test_worker_installs_vllm_from_saved_wheels_or_downloads(tmp_path, monkeypatch):
    wheels = tmp_path / "scribe-cache-wheels"
    (wheels / "wheels").mkdir(parents=True)
    (wheels / "scribe-cache.json").write_text(json.dumps({"kind": "wheels", "vllm_version": "0.35.0"}))
    monkeypatch.setattr(kaggle_worker, "INPUT", tmp_path)
    for offline_ok, version, expected in ((True, "0.35.0", 1), (False, "0.35.0", 2), (True, "0.36.0", 1)):
        calls = []

        class R:
            returncode = 0 if offline_ok else 1

        def fake_run(cmd, check=False, calls=calls):
            calls.append(cmd)
            return R()
        monkeypatch.setattr(kaggle_worker.subprocess, "run", fake_run)
        kaggle_worker.install_vllm(version)
        assert len(calls) == expected
        assert ("--no-index" in calls[0]) is (version == "0.35.0")
        assert f"vllm=={version}" in calls[-1]


# ---- the email ---------------------------------------------------------------------------------------------

def _finished(tmp_path, status):
    run = tmp_path / "runs" / "colon-2026-12-20-kaggle"
    run.mkdir(parents=True)
    (run / "summary.md").write_text("# Summary\nBest hypothesis: H1", encoding="utf-8")
    (run / "summary.html").write_text("<html>page</html>", encoding="utf-8")
    (run / "search.json").write_text("{}", encoding="utf-8")
    stage = tmp_path / "runs" / ".kaggle-colon-2026-12-20-kaggle"
    (stage / "result").mkdir(parents=True)
    (stage / "result" / "status.json").write_text(json.dumps(status))
    (stage / "result" / "vllm.log.txt").write_text("CUDA out of memory", encoding="utf-8")
    return run, stage


def test_email_carries_the_summary_page_and_the_run_folder(tmp_path):
    run, stage = _finished(tmp_path, {"status": "done", "model": "Qwen3-30B", "minutes": 16})
    msg = cloud.build_email("colon", run, stage, True, "me@gmail.com", ["me@gmail.com"])
    assert msg["Subject"] == "EnGuru-lite · colon · first pass ready"
    assert "Best hypothesis: H1" in msg.get_body(("plain",)).get_content()
    files = {a.get_filename(): a.get_content() for a in msg.iter_attachments()}
    assert set(files) == {"colon-summary.html", "colon-2026-12-20-kaggle.zip"}
    import io
    with zipfile.ZipFile(io.BytesIO(files["colon-2026-12-20-kaggle.zip"])) as z:
        assert "colon-2026-12-20-kaggle/search.json" in z.namelist()


def test_failure_email_has_the_error_and_the_model_log(tmp_path):
    run, stage = _finished(tmp_path, {"status": "failed", "error": "No model could run"})
    msg = cloud.build_email("colon", run, stage, False, "me@gmail.com", ["me@gmail.com"])
    text = msg.get_body(("plain",)).get_content()
    assert "did not finish" in msg["Subject"] and "No model could run" in text and "CUDA out of memory" in text
    assert "colon-summary.html" not in {a.get_filename() for a in msg.iter_attachments()}


# ---- the whole command: nothing private in the log --------------------------------------------------------

def test_cloud_command_logs_no_question_and_emails_the_result(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENGURU_TOPICS", cloud.pack_topics([str(_topic_file(tmp_path))]))
    for k, v in (("ENGURU_EMAIL_FROM", "me@gmail.com\n"), ("ENGURU_EMAIL_TO", "me@gmail.com"), ("SMTP_PASSWORD", "x")):
        monkeypatch.setenv(k, v)
    seen = {}

    def fake_run(topic, ts, cfg, run_dir, api=None, open_page=True, quiet=False, wait_minutes=0):
        seen.update(quiet=quiet, open_page=open_page, minutes=cfg["kaggle"]["max_minutes"], topic=topic.topic,
                    wait=wait_minutes)
        _finished(tmp_path, {"status": "done"})
        return 0
    sent = []
    monkeypatch.setattr(kaggle, "run", fake_run)
    monkeypatch.setattr(cloud, "send", lambda msg, sender, to, pw: sent.append((msg, sender, to)))
    args = argparse.Namespace(name="colon", quick=False)
    assert cloud.cloud(args) == 0
    assert seen == {"quiet": True, "open_page": False, "minutes": cloud.CLOUD_MAX_MINUTES, "topic": QUESTION,
                    "wait": cloud.CLOUD_WAIT_MINUTES}
    assert sent and sent[0][1] == "me@gmail.com" and sent[0][2] == ["me@gmail.com"]
    log = capsys.readouterr()
    assert "SECRET-IDEA-789" not in log.out + log.err and "colon" in log.out


def test_cloud_command_fails_before_using_the_gpu_without_email_secrets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in ("ENGURU_EMAIL_FROM", "ENGURU_EMAIL_TO", "SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(kaggle, "run", lambda *a, **k: pytest.fail("must not start Kaggle"))
    with pytest.raises(ConfigError, match="SMTP_PASSWORD"):
        cloud.cloud(argparse.Namespace(name="colon", quick=False))


# ---- the workflow: secrets and inputs never pasted into the shell ------------------------------------------

def test_workflow_passes_secrets_and_inputs_only_through_env():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "first-pass.yml").read_text(encoding="utf-8"))
    assert "schedule" not in wf[True] and "pull_request" not in wf[True]          # only by the button
    for step in wf["jobs"]["first-pass"]["steps"]:
        run = step.get("run", "")
        assert "secrets." not in run and "inputs." not in run, step.get("name")
    assert "--require-hashes" in wf["jobs"]["first-pass"]["steps"][2]["run"]


# ---- results saved to the private repository ---------------------------------------------------------------

def _bare_repo(tmp_path):
    import subprocess
    bare = tmp_path / "results.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    work = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True, capture_output=True)
    (work / "README.md").write_text("results")
    for a in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
              ["push", "-q", "origin", "HEAD:main"]):
        subprocess.run(["git", "-C", str(work), *a], check=True, capture_output=True)
    return bare


def _files_in(bare, path):
    import subprocess
    out = subprocess.run(["git", "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "main", path],
                         capture_output=True, text=True, check=True).stdout
    return sorted(out.split())


def test_result_folder_holds_the_page_the_run_and_meta(tmp_path):
    run, stage = _finished(tmp_path, {"status": "done", "model": "Qwen3-30B", "minutes": 16})
    dest = cloud.result_folder("colon", run, stage, True, True, tmp_path / "out")
    assert sorted(p.name for p in dest.iterdir()) == ["meta.json", "run.zip", "summary.html", "summary.md"]
    meta = json.loads((dest / "meta.json").read_text())
    assert meta["topic"] == "colon" and meta["status"] == "done" and meta["quick"] is True and meta["minutes"] == 16
    run2, stage2 = _finished(tmp_path / "f", {"status": "failed", "error": "No model could run"})
    dest2 = cloud.result_folder("colon", run2, stage2, False, False, tmp_path / "out2")
    assert json.loads((dest2 / "meta.json").read_text())["error"] == "No model could run"
    assert (dest2 / "vllm.log.txt").exists() and not (dest2 / "summary.html").exists()


def test_results_are_pushed_and_two_writers_do_not_clash(tmp_path, monkeypatch):
    bare = _bare_repo(tmp_path)
    monkeypatch.setattr(cloud, "RESULTS_REPO", str(bare))
    run, stage = _finished(tmp_path, {"status": "done"})
    folder = cloud.result_folder("colon", run, stage, True, False, tmp_path / "out")
    cloud.save_result(folder, "enguru/colon-1", "dummy-key", "enguru: colon")
    cloud.save_result(folder, "scribe/daily-digest-x", "dummy-key", "scribe")      # another writer, later
    cloud.save_result(folder, "enguru/colon-1", "dummy-key", "enguru: colon again")  # same run again: replaced
    assert _files_in(bare, "enguru") == [f"enguru/colon-1/{n}" for n in
                                         ("meta.json", "run.zip", "summary.html", "summary.md")]
    assert _files_in(bare, "scribe")


def test_a_saved_result_sends_no_email_here_and_a_failed_save_emails_it_all(tmp_path, monkeypatch):
    """research-results' publisher sends the notification (link + code); this command emails only as a fallback."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENGURU_TOPICS", cloud.pack_topics([str(_topic_file(tmp_path))]))
    for k, v in (("ENGURU_EMAIL_FROM", "me@gmail.com"), ("ENGURU_EMAIL_TO", "me@gmail.com"), ("SMTP_PASSWORD", "x"),
                 ("RESULTS_DEPLOY_KEY", "-----BEGIN KEY-----"), ("GITHUB_RUN_ID", "4242")):
        monkeypatch.setenv(k, v)

    def fake_run(*a, **k):
        if not (tmp_path / "runs").exists():
            _finished(tmp_path, {"status": "done"})
        return 0
    monkeypatch.setattr(kaggle, "run", fake_run)
    pushed, sent = [], []
    monkeypatch.setattr(cloud, "save_result", lambda folder, where, key, msg: pushed.append(
        (where, json.loads((folder / "meta.json").read_text())["run_id"])))
    monkeypatch.setattr(cloud, "send", lambda msg, *a: sent.append(msg))
    assert cloud.cloud(argparse.Namespace(name="colon", quick=False)) == 0
    assert len(pushed) == 1 and pushed[0][0].startswith("enguru/colon-") and pushed[0][1] == "4242"
    assert sent == []

    def broken(*a):
        raise RuntimeError("network")
    monkeypatch.setattr(cloud, "save_result", broken)
    assert cloud.cloud(argparse.Namespace(name="colon", quick=False)) == 0
    assert "Best hypothesis" in sent[0].get_body(("plain",)).get_content()


def test_a_bad_question_is_saved_as_a_failure_not_lost(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENGURU_TOPICS", json.dumps({"plan-1": {"topic": "too short"}}))
    for k, v in (("ENGURU_EMAIL_FROM", "me@gmail.com"), ("ENGURU_EMAIL_TO", "me@gmail.com"), ("SMTP_PASSWORD", "x"),
                 ("RESULTS_REPO_URL", "x")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(kaggle, "run", lambda *a, **k: pytest.fail("must not reach Kaggle"))
    saved = []
    monkeypatch.setattr(cloud, "save_result", lambda folder, where, key, msg: saved.append(
        json.loads((folder / "meta.json").read_text())))
    assert cloud.cloud(argparse.Namespace(name="plan-1", quick=False)) == 1
    assert saved[0]["status"] == "failed" and "10-2000 characters" in saved[0]["error"]


def test_a_wrong_topic_name_never_lists_the_private_ones():
    text = cloud.pack_topics.__globals__["yaml"].safe_dump({"secret_idea_a": {"topic": "x" * 20}, "secret_idea_b": {"topic": "y" * 20}})
    with pytest.raises(ConfigError) as err:
        cloud.topic_from_secret("typo", text, Path("unused"))
    assert "secret_idea" not in str(err.value)

def test_results_can_be_saved_with_a_token_url_instead_of_the_deploy_key(tmp_path, monkeypatch):
    """The private Research Planner workflow saves with its own GITHUB_TOKEN (an https URL), no deploy key."""
    bare = _bare_repo(tmp_path)
    monkeypatch.setenv("RESULTS_REPO_URL", str(bare))
    run, stage = _finished(tmp_path, {"status": "done"})
    (run / "topic.json").write_text(json.dumps({"topic": QUESTION}), encoding="utf-8")
    folder = cloud.result_folder("plan-1", run, stage, True, False, tmp_path / "out")
    assert json.loads((folder / "meta.json").read_text())["question"] == QUESTION
    cloud.save_result(folder, "enguru/plan-1", "", "enguru: plan-1")
    assert "enguru/plan-1/summary.html" in _files_in(bare, "enguru")


def test_a_busy_notebook_is_waited_for_not_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(kaggle.time, "sleep", lambda s: None)
    clock = iter(range(0, 10**6, 30))
    monkeypatch.setattr(kaggle.time, "monotonic", lambda: next(clock))
    states = iter(["running", "running", "complete"])

    class Api(StateApi):
        def quota_left(self):
            return None

        def state(self, ref):
            return next(states, "complete"), ""
    reached = []
    monkeypatch.setattr(kaggle, "saved_downloads", lambda api, cfg: reached.append("prepared") or [])
    monkeypatch.setattr(kaggle, "prepare", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop here")))
    topic, ts = load_topic(_topic_file(tmp_path))
    with pytest.raises(RuntimeError, match="stop here"):           # got past the busy check to the next step
        kaggle.run(topic, ts, load_settings(ts, root=tmp_path), tmp_path / "run", api=Api({}), quiet=True,
                   wait_minutes=60)
    assert reached == ["prepared"]
    always = StateApi({"someone/enguru-lite-worker": "running"})
    always.quota_left = lambda: None
    with pytest.raises(RuntimeError, match="still busy"):
        kaggle.run(topic, ts, load_settings(ts, root=tmp_path), tmp_path / "run", api=always, quiet=True,
                   wait_minutes=1)


def test_saved_plan_carries_the_numbers_for_its_card(tmp_path):
    run, stage = _finished(tmp_path, {"status": "done"})
    for step, data in {"read": {"cards": [{}] * 80}, "literature": {"themes": [1, 2, 3, 4]},
                       "data": {"n_datasets": 71, "datasets": [{"public": True}, {"public": False}, {"public": True}]},
                       "gaps": {"gaps": [1, 2, 3, 4, 5]},
                       "results": {"metrics": [{"metric": "AUC", "median": 0.804, "n": 41}]},
                       "hypothesis": {"final": {"statement": "If we fuse H&E and clinical data, C-index rises.", "total": 17}}}.items():
        (run / f"{step}.json").write_text(json.dumps(data), encoding="utf-8")
    meta = json.loads((cloud.result_folder("p", run, stage, True, False, tmp_path / "o") / "meta.json").read_text())
    assert meta["highlights"] == {"papers_read": 80, "themes": 4, "datasets": 71, "public_datasets": 2, "gaps": 5,
                                  "top_metric": {"metric": "AUC", "median": 0.804, "n": 41},
                                  "hypothesis": "If we fuse H&E and clinical data, C-index rises.", "score": 17}


def test_collect_refuses_another_runs_result_and_retries_a_failed_download(tmp_path, monkeypatch):
    monkeypatch.setattr(kaggle.time, "sleep", lambda s: None)
    blob = tmp_path / "r.zip"
    with zipfile.ZipFile(blob, "w") as z:
        z.writestr("status.json", json.dumps({"status": "done"}))
        z.writestr("job.json", json.dumps({"token": "theirs"}))
        z.writestr("run/summary.html", "<html>theirs</html>")
    tries = []

    class Api:
        def download(self, kernel, folder):
            tries.append(1)
            if len(tries) < 3:
                raise ConnectionError("blip")
            (folder / "result.zip").write_bytes(blob.read_bytes())
    st = kaggle.collect(Api(), "k", tmp_path / "stage", tmp_path / "run", token="mine")  # noqa: S106
    assert len(tries) == 3 and st["status"] == "failed" and "another run" in st["error"]
    assert json.loads((tmp_path / "stage" / "result" / "status.json").read_text())["status"] == "failed"
    assert not (tmp_path / "run" / "summary.html").exists()
