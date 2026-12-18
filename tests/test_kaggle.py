import json
import zipfile

import pytest

from enguru_lite import kaggle
from enguru_lite.config import load_settings, load_topic


def test_job_package_holds_no_secrets_and_inlines_your_results(tmp_path, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", "SECRET-NCBI-123")
    (tmp_path / "res.md").write_text("OS C-index 0.742")
    (tmp_path / "t.yaml").write_text("topic: Does X improve survival in colon cancer?\nmy_results_file: res.md\n")
    topic, ts = load_topic(tmp_path / "t.yaml")
    cfg = load_settings(ts, root=tmp_path)
    run = tmp_path / "run"
    run.mkdir()
    (run / "search.json").write_text("{}")
    data, kernel, token = kaggle.prepare(tmp_path / "stage", topic, ts, cfg, run, "someone")
    assert json.loads((data / "topic.json").read_text())["my_results"] == "OS C-index 0.742"
    assert "run.zip" in {p.name for p in data.iterdir()}                       # an earlier run continues
    meta = json.loads((kernel / "kernel-metadata.json").read_text())
    assert meta["is_private"] == "true" and meta["machine_shape"] == "NvidiaTeslaT4"
    assert token in (kernel / "enguru_lite_worker.py").read_text()
    for f in data.iterdir():
        blob = f.read_bytes()
        if f.suffix == ".zip":
            with zipfile.ZipFile(f) as z:
                assert not any(n.endswith(".env") for n in z.namelist())
                blob = b"".join(z.read(n) for n in z.namelist())
        assert b"SECRET-NCBI-123" not in blob


class FakeApi:
    def __init__(self, zip_path):
        self.zip_path = zip_path

    def download(self, kernel, folder):
        (folder / "result.zip").write_bytes(self.zip_path.read_bytes())


def test_collect_brings_the_run_back_and_refuses_unsafe_paths(tmp_path):
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("status.json", json.dumps({"status": "done", "model": "m"}))
        z.writestr("run/summary.html", "<html></html>")
    st = kaggle.collect(FakeApi(good), "k", tmp_path / "stage", tmp_path / "run")
    assert st["status"] == "done" and (tmp_path / "run" / "summary.html").exists()
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../../evil.sh", "x")
    with pytest.raises(RuntimeError, match="unsafe path"):
        kaggle.collect(FakeApi(bad), "k", tmp_path / "stage2", tmp_path / "run2")


def test_worker_finds_code_and_run_whether_kaggle_unzipped_them_or_not(tmp_path, monkeypatch):
    import shutil

    from enguru_lite import kaggle_worker
    from enguru_lite.config import PACKAGE
    for unzipped in (False, True):
        job = tmp_path / f"job{unzipped}"
        job.mkdir()
        if unzipped:                                       # what Kaggle does to a dataset's zip files
            shutil.copytree(PACKAGE, job / "code" / "enguru_lite")
            (job / "run").mkdir()
            (job / "run" / "search.json").write_text("{}")
        else:
            with zipfile.ZipFile(job / "code.zip", "w") as z:
                z.write(PACKAGE / "__init__.py", "enguru_lite/__init__.py")
            with zipfile.ZipFile(job / "run.zip", "w") as z:
                z.writestr("search.json", "{}")
        monkeypatch.setattr(kaggle_worker, "JOB", job)
        code = tmp_path / f"code{unzipped}"
        run = kaggle_worker.unpack(code)
        assert (code / "enguru_lite" / "__init__.py").exists() and (run / "search.json").exists()
