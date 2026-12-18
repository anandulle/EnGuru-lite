"""Runs the steps in order, unattended. Each step's output is saved as <run>/<step>.json: a run that stops (power,
network, Ctrl-C) resumes where it stopped and never pays twice for the same model work."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from datetime import date
from pathlib import Path

from enguru_lite.config import Topic, llm_api_key, secrets
from enguru_lite.llm import LLM, make_backend
from enguru_lite.pubmed import PubMed
from enguru_lite.steps import evidence_tables, gaps, hypothesis, literature, read, report, screen, search

logger = logging.getLogger(__name__)
STEPS = ["search", "screen", "read", "literature", "data", "results", "gaps", "hypothesis"]


def run_dir_for(topic: Topic, out: Path | None) -> Path:
    if out:
        return out
    stem = topic.source.stem if topic.source else re.sub(r"[^a-z0-9]+", "-", topic.topic.lower())[:40].strip("-")
    return Path("runs") / f"{stem}-{date.today().isoformat()}"


def fingerprint(topic: Topic, cfg: dict) -> str:
    """What the results depend on (not speed settings): a change means the saved steps are stale."""
    llm = {k: v for k, v in cfg["llm"].items() if k not in ("concurrency", "timeout_seconds", "retries", "base_url")}
    key = json.dumps([topic.topic, topic.context, topic.my_results, topic.years, topic.seed_papers, llm,
                      cfg["search"], cfg["read"], cfg["hypothesis"]], sort_keys=True)
    return hashlib.sha256(key.encode()).hexdigest()[:16]


class Run:
    def __init__(self, topic: Topic, cfg: dict, run_dir: Path, llm: LLM | None = None, pubmed: PubMed | None = None):
        self.topic, self.cfg, self.dir = topic, cfg, Path(run_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)                       # your run, readable only by you
        s = secrets()
        self.llm = llm or LLM(make_backend(cfg["llm"], llm_api_key(cfg)), cfg["llm"]["retries"], cfg["llm"]["concurrency"])
        self.pubmed = pubmed or PubMed(s["ncbi_api_key"], s["contact_email"])

    def path(self, step: str) -> Path:
        return self.dir / f"{step}.json"

    def load(self, step: str):
        p = self.path(step)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def save(self, step: str, data) -> None:
        tmp = self.path(step).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path(step))                     # atomic: a crash never leaves half a file

    def step(self, name: str, fn):
        cached = self.load(name)
        if cached is not None:
            logger.info("%-10s done earlier (saved)", name)
            return cached
        logger.info("%-10s running ...", name)
        t0, calls = time.monotonic(), self.llm.calls
        result = fn()
        self.save(name, result)
        logger.info("%-10s finished in %.0f s (%d model calls)", name, time.monotonic() - t0, self.llm.calls - calls)
        return result

    def redo(self, step: str) -> None:
        for later in STEPS[STEPS.index(step):]:
            self.path(later).unlink(missing_ok=True)

    def execute(self) -> dict:
        t, cfg, llm, pm = self.topic, self.cfg, self.llm, self.pubmed
        stamp = fingerprint(t, cfg)
        before = self.load("topic")
        if before and before.get("fingerprint") != stamp:
            logger.info("The topic or settings changed since this folder's last run: starting from the search again.")
            self.redo("search")
        self.save("topic", {"topic": t.topic, "context": t.context, "my_results": t.my_results, "years": t.years,
                            "seed_papers": t.seed_papers, "model": cfg["llm"]["model"], "provider": cfg["llm"]["provider"],
                            "fingerprint": stamp})
        found = self.step("search", lambda: search.run(t, llm, pm, cfg))
        if not found["papers"]:
            raise RuntimeError("PubMed found no usable papers. Make the topic broader or raise 'years'.")
        screened = self.step("screen", lambda: screen.run(t, found, llm, cfg))
        if not screened["to_read"]:
            raise RuntimeError("No abstract was judged relevant. Make the topic broader, or check the criteria in search.json.")
        cards = self.step("read", lambda: read.run(t, found, screened, llm))
        lit = self.step("literature", lambda: literature.run(t, found, cards, llm))
        data = self.step("data", lambda: evidence_tables.data_table(cards["cards"]))
        results = self.step("results", lambda: evidence_tables.results_table(cards["cards"], lit["themes"]))
        gap = self.step("gaps", lambda: gaps.run(t, found, cards, lit, data, results, llm))
        hyp = self.step("hypothesis", lambda: hypothesis.run(t, gap, data, llm, pm, cfg, cards))
        ctx = report.context(t, found, screened, cards, lit, data, results, gap, hyp, cfg["llm"]["model"], pm)
        return report.write(self.dir, ctx)
