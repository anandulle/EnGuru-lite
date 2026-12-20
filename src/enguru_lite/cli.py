"""The command line behind ./enguru. Each command is a few lines; the work lives in the modules it calls.

    first pass      check · run · kaggle · render · new · cloud · pack-topics
    scientist team  scientist · full · verify · brief · pubmed
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
from pathlib import Path

from enguru_lite.config import PACKAGE, ConfigError, llm_api_key, load_settings, load_topic, secrets
from enguru_lite.llm import LLM, LLMError, make_backend
from enguru_lite.pipeline import STEPS, Run, run_dir_for
from enguru_lite.pubmed import PubMed
from enguru_lite.team import STAGES

QUICK = {"search": {"max_papers": 60}, "read": {"max_papers": 15, "max_reviews": 3}, "hypothesis": {"candidates": 3}}


# ---------------------------------------------------------------- helpers

def _logging(log_file: Path | None = None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", handlers=handlers,
                        force=True)
    for noisy in ("httpx", "httpcore"):                   # they would log request URLs; keep them quiet
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _merge(a: dict, b: dict) -> dict:
    return {**a, **{k: _merge(a.get(k, {}), v) if isinstance(v, dict) else v for k, v in b.items()}}


def _topic(args) -> tuple:
    """(topic, topic settings, full settings); --quick shrinks the run."""
    topic, topic_settings = load_topic(args.topic)
    if getattr(args, "quick", False):
        topic_settings = _merge(QUICK, topic_settings)
    return topic, topic_settings, load_settings(topic_settings)


def _out(topic, args, kaggle: bool = False) -> Path:
    """runs/<topic>-<date>[-quick][-kaggle], or --out."""
    if args.out:
        return Path(args.out).expanduser()
    out = run_dir_for(topic, None)
    return out.with_name(out.name + ("-quick" if args.quick else "") + ("-kaggle" if kaggle else ""))


def _pubmed() -> PubMed:
    s = secrets()
    return PubMed(s["ncbi_api_key"], s["contact_email"])


# ---------------------------------------------------------------- first pass

def check(args) -> int:
    topic, _, cfg = _topic(args)
    print(f"Topic file   ok: {topic.source}")
    print(f"Model        {cfg['llm']['provider']} / {cfg['llm']['model']}")
    backend = make_backend(cfg["llm"], llm_api_key(cfg))
    problem = backend.check()
    if problem:
        print(f"Model        PROBLEM: {problem}")
        return 1
    try:
        answer = LLM(backend, retries=1).ask('Reply with {"ok": true}.', "You test a connection.",
                                             lambda d: None if d.get("ok") is True else 'answer {"ok": true}')
    except LLMError as exc:
        print(f"Model        PROBLEM: {exc}")
        return 1
    print("Model        ok: answers in JSON" if answer else "Model        PROBLEM: no valid JSON answer")
    try:
        n = _pubmed().search("colorectal cancer", retmax=0)["count"]
        key = "set" if secrets()["ncbi_api_key"] else "not set (slower, fine)"
        print(f"PubMed       ok ({n:,} hits for a test query; API key {key})")
    except RuntimeError as exc:
        print(f"PubMed       PROBLEM: {exc}")
        return 1
    return 0 if answer else 1


def run(args) -> int:
    topic, _, cfg = _topic(args)
    out = _out(topic, args)
    out.mkdir(parents=True, exist_ok=True)
    _logging(out / "run.log")
    logging.info("Topic: %s", topic.topic[:120])
    logging.info("Run folder: %s", out.resolve())
    r = Run(topic, cfg, out)
    if args.redo:
        r.redo(args.redo)
    logging.info("Done. Open: %s", Path(r.execute()["html"]).resolve())
    return 0


def kaggle_run(args) -> int:
    from enguru_lite import kaggle
    topic, topic_settings, cfg = _topic(args)
    out = _out(topic, args, kaggle=True)
    for later in STEPS[STEPS.index(args.redo):] if args.redo else []:
        (out / f"{later}.json").unlink(missing_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    return kaggle.run(topic, topic_settings, cfg, out)


def render(args) -> int:
    from enguru_lite.steps import report
    files = report.redraw(Path(args.run_dir).expanduser(), _pubmed())
    print(f"Redrawn: {Path(files['html']).resolve()}" if files else f"{args.run_dir} is not a finished run.")
    return 0 if files else 1


def new(args) -> int:
    dest = Path("topics") / f"{args.name.removesuffix('.yaml')}.yaml"
    if dest.exists():
        print(f"{dest} exists already; edit it, or pick another name.")
        return 1
    dest.parent.mkdir(exist_ok=True)
    shutil.copy(PACKAGE / "topic_template.yaml", dest)
    print(f"Created {dest}. Write your topic in it, then: ./enguru run {dest}")
    return 0


# ---------------------------------------------------------------- scientist team

def scientist(args) -> int:
    from enguru_lite.team.launch import run_team
    return run_team(args, load_settings())


def full(args) -> int:
    """First pass (Kaggle, or --local), then the scientist team on the same run folder."""
    topic, _, _ = _topic(args)
    args.out, args.redo = str(_out(topic, args, kaggle=not args.local)), None
    code = run(args) if args.local else kaggle_run(args)
    if code:
        return code
    args.run_dir, args.model, args.minutes = args.out, None, None
    return scientist(args)


def verify(args) -> int:
    from enguru_lite.team.verify import verify_cmd
    return verify_cmd(args)


def brief(args) -> int:
    from enguru_lite.team.page import brief_cmd
    return brief_cmd(args)


def pubmed(args) -> int:
    from enguru_lite.team.pubmed_tool import pubmed_tool
    return pubmed_tool(args)


# ---------------------------------------------------------------- parser

def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="enguru-lite", description="A research topic in; a checked hypothesis and PI brief out.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, text, *, topic=False, run_dir=False, first_pass=False):
        p = sub.add_parser(name, help=text)
        p.set_defaults(fn=fn)
        if topic:
            p.add_argument("topic", help="topics/<name>.yaml")
        if run_dir:
            p.add_argument("run_dir", help="runs/<folder>")
        if first_pass:
            p.add_argument("--out", help="run folder (default runs/<topic>-<date>...)")
            p.add_argument("--quick", action="store_true", help="a small, fast run (60 abstracts, 15 read)")
        return p

    redo = {"choices": STEPS, "help": "run this step and all later ones again"}
    cmd("check", check, "check the topic file, the model and PubMed", topic=True)
    cmd("run", run, "the first pass on this machine", topic=True, first_pass=True).add_argument("--redo", **redo)
    cmd("kaggle", kaggle_run, "the first pass on Kaggle's free GPUs (Qwen3-30B)", topic=True,
        first_pass=True).add_argument("--redo", **redo)
    cmd("render", render, "redraw a finished run's summary page (no model calls)", run_dir=True)
    cmd("new", new, "create a topic file from the template").add_argument("name")

    sc = cmd("scientist", scientist, "the Claude agent team -> scientist/brief.html", run_dir=True)
    sc.add_argument("--model", help="conductor model (default: settings scientist.model)")
    sc.add_argument("--minutes", type=int, help="time limit (default: settings scientist.max_minutes)")
    sc.add_argument("--redo", choices=STAGES, help="redo this stage and the ones that depend on it")
    cmd("full", full, "first pass (Kaggle, or --local), then the scientist team", topic=True,
        first_pass=True).add_argument("--local", action="store_true", help="first pass on this machine, not Kaggle")
    cmd("verify", verify, "check the team's files: PMIDs, quotes, numbers, licences", run_dir=True).add_argument(
        "--only", choices=STAGES)
    cmd("brief", brief, "redraw scientist/brief.html (no model calls)", run_dir=True)
    from enguru_lite.cloud import cloud, pack
    cl = cmd("cloud", cloud, "the first pass started by GitHub Actions; the result is emailed (see deploy/CLOUD.md)")
    cl.add_argument("name", help="the topic's name in the ENGURU_TOPICS secret")
    cl.add_argument("--quick", action="store_true", help="a small, fast run (60 abstracts, 15 read)")
    cmd("pack-topics", pack, "print topic files as one YAML text for the ENGURU_TOPICS secret").add_argument(
        "files", nargs="+", help="topics/<name>.yaml ...")
    pt = cmd("pubmed", pubmed, 'PubMed tool: search "query" [--since YEAR] [--max N] | show PMID ...')
    pt.add_argument("action", choices=["search", "show"])
    pt.add_argument("terms", nargs="+")
    pt.add_argument("--since", type=int)
    pt.add_argument("--max", type=int, default=20)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    _logging()
    try:
        return args.fn(args)
    except ConfigError as exc:
        print(f"Settings problem: {exc}", file=sys.stderr)
        return 2
    except (LLMError, RuntimeError) as exc:
        logging.error("Stopped: %s", exc)
        logging.error("Fix the cause and run the same command again: finished steps are kept.")
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to continue where it stopped.", file=sys.stderr)
        return 130
    except Exception:                                    # a bug: keep the full trace in run.log, resume works
        logging.exception("Unexpected error. Finished steps are kept; please report the trace above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
