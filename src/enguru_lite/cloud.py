"""The first pass with no laptop: GitHub Actions starts it, Kaggle's GPUs run it, the result comes by email.

    enguru pack-topics topics/a.yaml topics/b.yaml     -> one YAML text for the GitHub secret ENGURU_TOPICS
    python -m enguru_lite cloud <name> [--quick]       (what .github/workflows/first-pass.yml runs)

Your questions are private but the repository and its Actions logs are public, so:
  - the topics travel only in the secret ENGURU_TOPICS (a mapping: name -> the topic file's content);
  - this command prints the topic's NAME, Kaggle's state and timings, never the question, the search or a result;
  - everything else (the summary, the run folder, any error and the model server's log) goes only to your email.

Results: saved to your PRIVATE results repository (<owner>/research-results, or $RESULTS_REPO; enguru/<run>/: summary.html, summary.md,
run.zip, meta.json) with the deploy key RESULTS_DEPLOY_KEY (or $RESULTS_REPO_URL). Its publisher then locks the
page with a one-time code, puts it on the site and emails you the link and code. If saving fails (or there is no
key), the full result is emailed from here instead, so it is never lost.

Email: Gmail, from ENGURU_EMAIL_FROM to ENGURU_EMAIL_TO with the app password SMTP_PASSWORD (465, then 587).
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import smtplib
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from email.message import EmailMessage
from pathlib import Path

import yaml

from enguru_lite.config import ConfigError, _yaml, load_settings, load_topic


def results_repo_url() -> str:
    """$RESULTS_REPO_URL (https with a token), else git@github.com:<$RESULTS_REPO or <owner>/research-results>.git"""
    if os.environ.get("RESULTS_REPO_URL"):
        return os.environ["RESULTS_REPO_URL"]
    repo = os.environ.get("RESULTS_REPO") or f"{os.environ.get('GITHUB_REPOSITORY_OWNER', '')}/research-results"
    return f"git@github.com:{repo}.git"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
CLOUD_MAX_MINUTES = 170          # the Kaggle session's own limit
CLOUD_WAIT_MINUTES = 60          # wait this long for an earlier run on the same Kaggle notebook (the job allows 330)
MAX_ATTACH = 20 * 2**20          # Gmail accepts 25 MB per message


# ---- topics <-> the secret --------------------------------------------------------------------------------

def pack_topics(paths: list[str]) -> str:
    """Topic files -> the text for ENGURU_TOPICS. Each file is checked exactly as a run checks it, and
    my_results_file is read now and inlined (that path will not exist in the cloud)."""
    packed = {}
    for p in paths:
        path = Path(p)
        topic, settings = load_topic(path)                   # the run's own checks: template text, keys
        load_settings(settings)                              # ...and no key-like value in its settings block
        data = _yaml(path.expanduser().resolve())
        if data.pop("my_results_file", None):
            data["my_results"] = topic.my_results
        name = path.stem
        if not NAME.match(name):
            raise ConfigError(f"{path.name}: use letters, digits, '-', '_' or '.' in the file name")
        packed[name] = data
    return yaml.safe_dump(packed, sort_keys=False, allow_unicode=True, width=110)


def topic_from_secret(name: str, text: str, folder: Path) -> Path:
    """Write topic <name> from the secret's text to folder/<name>.yaml (readable only by you)."""
    if not NAME.match(name):
        raise ConfigError("the topic name may use letters, digits, '-', '_' and '.' only")
    try:
        topics = yaml.safe_load(text or "") or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"ENGURU_TOPICS is not valid YAML (line {getattr(exc, 'problem_mark', '?')})") from None
    if not isinstance(topics, dict) or not topics:
        raise ConfigError("ENGURU_TOPICS is empty: make it with `enguru pack-topics topics/*.yaml`")
    if name not in topics:
        # never list the other names: in the public workflow this message lands in a public log
        raise ConfigError(f"no topic '{name}' in ENGURU_TOPICS (check the name; `enguru pack-topics` lists them)")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.yaml"
    path.write_text(yaml.safe_dump(topics[name], sort_keys=False, allow_unicode=True), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


# ---- the email --------------------------------------------------------------------------------------------

def _zip_folder(folder: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, Path(folder.name) / p.relative_to(folder))
    return buf.getvalue()


def build_email(name: str, run_dir: Path, stage: Path, ok: bool, sender: str, to: list[str]) -> EmailMessage:
    """The result as an email: summary.md as the text, summary.html and the whole run folder attached.
    On failure: the error and the end of the model server's log, so nothing private lands in public logs."""
    msg = EmailMessage()
    msg["From"], msg["To"] = f"EnGuru-lite <{sender}>", ", ".join(to)
    status = {}
    try:
        status = json.loads((stage / "result" / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if ok:
        msg["Subject"] = f"EnGuru-lite · {name} · first pass ready"
        summary = run_dir / "summary.md"
        body = [f"First pass finished on Kaggle ({status.get('model', 'Qwen3-30B')}, {status.get('minutes', '?')} min).",
                "",
                "Open the attached summary.html in a browser: hover any number to see the sentence it comes from.",
                "The scientist team (Claude agents) can continue from the attached run folder on your laptop:",
                f"  unzip it into runs/, then:  ./enguru scientist runs/{run_dir.name}",
                "", "-" * 70, "",
                summary.read_text(encoding="utf-8") if summary.is_file() else "(no summary.md in the run)"]
    else:
        msg["Subject"] = f"EnGuru-lite · {name} · first pass did not finish"
        vllm = stage / "result" / "vllm.log.txt"
        body = [f"The Kaggle run ended: {status.get('status', 'no result')}",
                f"Error: {status.get('error', 'see the Actions log for the step that failed')}",
                "", "Finished steps are in the attached run folder (if any). Run the workflow again to retry.",
                "", "--- end of the model server's log ---",
                vllm.read_text(encoding="utf-8", errors="replace")[-4000:] if vllm.is_file() else "(none)"]
    msg.set_content("\n".join(body))
    attached = 0
    html = run_dir / "summary.html"
    if ok and html.is_file():
        data = html.read_bytes()
        msg.add_attachment(data, maintype="text", subtype="html", filename=f"{name}-summary.html")
        attached += len(data)
    if run_dir.is_dir() and any(run_dir.iterdir()):
        data = _zip_folder(run_dir)
        if attached + len(data) <= MAX_ATTACH:
            msg.add_attachment(data, maintype="application", subtype="zip", filename=f"{run_dir.name}.zip")
    return msg


def send(msg: EmailMessage, sender: str, to: list[str], password: str) -> None:
    """Gmail on 465 (SSL), then 587 (STARTTLS). Gmail answers a wrong app password by dropping the
    connection, so that case gets its own message."""
    errors = []
    for port in (465, 587):
        stage = "connecting"
        try:
            ctx = ssl.create_default_context()
            server = smtplib.SMTP_SSL("smtp.gmail.com", port, timeout=60, context=ctx) if port == 465 \
                else smtplib.SMTP("smtp.gmail.com", port, timeout=60)
            with server:
                if port == 587:
                    stage = "starting TLS"
                    server.starttls(context=ctx)
                stage = "logging in"
                server.login(sender, password)
                stage = "sending"
                server.send_message(msg, from_addr=sender, to_addrs=to)
            return
        except smtplib.SMTPAuthenticationError:
            raise RuntimeError("Gmail refused the app password (SMTP_PASSWORD)") from None
        except (smtplib.SMTPException, OSError) as exc:
            errors.append(f"port {port} while {stage}: {exc}")
    hint = (" Gmail drops the connection on a wrong app password: make a new one for ENGURU_EMAIL_FROM's account."
            if all("logging in" in e for e in errors) else "")
    raise RuntimeError("could not send the email (" + "; ".join(errors) + ")." + hint)


# ---- results -> the private repository research-results ----------------------------------------------

def _status(stage: Path) -> dict:
    try:
        return json.loads((stage / "result" / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def highlights(run_dir: Path) -> dict:
    """The numbers Research Runner shows on a saved plan's card (best effort: any missing part is left out)."""
    def load(step):
        try:
            return json.loads((run_dir / f"{step}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    out = {}
    try:
        out["papers_read"] = len(load("read").get("cards") or [])
        out["themes"] = len(load("literature").get("themes") or [])
        data = load("data")
        out["datasets"] = int(data.get("n_datasets") or len(data.get("datasets") or []))
        public = data.get("public")                  # the total; "datasets" holds only the top rows
        out["public_datasets"] = int(public) if isinstance(public, int) and not isinstance(public, bool) else \
            sum(1 for d in data.get("datasets") or [] if isinstance(d, dict) and d.get("public"))
        out["gaps"] = len(load("gaps").get("gaps") or [])
        metrics = load("results").get("metrics") or []
        if metrics and isinstance(metrics[0], dict):
            out["top_metric"] = {"metric": metrics[0].get("metric"), "median": metrics[0].get("median"),
                                 "n": metrics[0].get("n")}
        final = load("hypothesis").get("final") or {}
        if final.get("statement"):
            out["hypothesis"] = str(final["statement"])[:600]
            out["score"] = final.get("total")
    except Exception:  # noqa: BLE001, S110 - a card without numbers is fine
        pass
    return {k: v for k, v in out.items() if v not in (None, "", 0) or k in ("gaps",)}


def result_folder(name: str, run_dir: Path, stage: Path, ok: bool, quick: bool, dest: Path) -> Path:
    """What Research Runner shows for one run: summary.html/.md, run.zip (to continue with the scientist team on a
    laptop) and meta.json. A failed run keeps its error and the end of the model server's log instead."""
    dest.mkdir(parents=True, exist_ok=True)
    st = _status(stage)
    question = ""
    try:
        question = json.loads((run_dir / "topic.json").read_text(encoding="utf-8")).get("topic", "")[:400]
    except (OSError, ValueError, AttributeError):
        pass
    meta = {"project": "enguru", "topic": name, "question": question, "run": run_dir.name,
            "run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "label": " ".join(os.environ.get("ENGURU_LABEL", "").split())[:60],   # your own short name for it
            "status": "done" if ok else "failed",
            "quick": bool(quick), "model": st.get("model"), "minutes": st.get("minutes"),
            "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if ok:
        meta["highlights"] = highlights(run_dir)
        for f in ("summary.html", "summary.md"):
            if (run_dir / f).is_file():
                shutil.copy(run_dir / f, dest / f)
    else:
        meta["error"] = str(st.get("error") or st.get("status") or "the run did not finish")[-2000:]
        vllm = stage / "result" / "vllm.log.txt"
        if vllm.is_file():
            (dest / "vllm.log.txt").write_text(vllm.read_text(encoding="utf-8", errors="replace")[-20000:],
                                               encoding="utf-8")
    if run_dir.is_dir() and any(run_dir.iterdir()):
        (dest / "run.zip").write_bytes(_zip_folder(run_dir))
    (dest / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return dest


def save_result(folder: Path, where: str, key: str, message: str, attempts: int = 3) -> None:
    """Push folder to <where> in research-results with the deploy key (it can write to that repository only)."""
    url = results_repo_url()
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ)
        if key.strip():                              # the deploy key (from the public repositories' workflows)
            key_file = Path(tmp) / "key"
            key_file.write_text(key.strip() + "\n", encoding="utf-8")
            key_file.chmod(0o600)
            env["GIT_SSH_COMMAND"] = (f"ssh -i {key_file} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new "
                                      "-o UserKnownHostsFile=/dev/null")
        repo = Path(tmp) / "repo"

        def git(*a, check=True):
            return subprocess.run(["git", "-C", str(repo), *a], env=env, check=check, capture_output=True, text=True)
        subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(repo)], env=env, check=True,
                       capture_output=True, text=True)
        git("config", "user.name", "research-bot")
        git("config", "user.email", "research-bot@users.noreply.github.com")
        target = repo / where
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(folder, target)
        git("add", "-A", where)
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            return                                    # identical to what is saved already
        git("commit", "-q", "-m", message)
        for i in range(attempts):                     # Scribe may push at the same moment: rebase and retry
            if git("push", "-q", "origin", "HEAD", check=False).returncode == 0:
                return
            if i + 1 < attempts:
                time.sleep(3 * (i + 1))
                if git("pull", "-q", "--rebase", "origin", "HEAD", check=False).returncode != 0:
                    git("rebase", "--abort", check=False)
                    break
        raise RuntimeError("could not push the result to research-results")


# ---- the command ------------------------------------------------------------------------------------------

def cloud(args) -> int:
    """Run the first pass on Kaggle for one topic and save the result (or, if saving is impossible, email it).
    Whatever happens after the email secrets are checked, a result is saved: a failure is saved with its reason."""
    from datetime import date

    from enguru_lite import kaggle
    from enguru_lite.cli import _merge, _out, _topic

    sender = os.environ.get("ENGURU_EMAIL_FROM", "").strip()
    to = [a.strip() for a in os.environ.get("ENGURU_EMAIL_TO", "").split(",") if a.strip()]
    password = (os.environ.get("SMTP_PASSWORD") or "").strip()
    missing = [n for n, v in (("ENGURU_EMAIL_FROM", sender), ("ENGURU_EMAIL_TO", to), ("SMTP_PASSWORD", password)) if not v]
    if missing:                                       # fail before spending GPU time on a result nobody receives
        raise ConfigError("missing GitHub secret(s): " + ", ".join(missing))
    if not NAME.match(args.name or ""):
        raise ConfigError("the topic name may use letters, digits, '-', '_' and '.' only")

    print(f"Topic: {args.name}{' (quick trial)' if args.quick else ''}", flush=True)
    run_dir = Path("runs") / f"{args.name}-{date.today().isoformat()}{'-quick' if args.quick else ''}-kaggle"
    try:
        path = topic_from_secret(args.name, os.environ.get("ENGURU_TOPICS", ""), Path("topics"))
        args.topic, args.out = str(path), None
        topic, topic_settings, cfg = _topic(args)
        override = {"max_minutes": min(CLOUD_MAX_MINUTES, cfg["kaggle"]["max_minutes"])}
        for key, env in (("kernel", "ENGURU_KAGGLE_KERNEL"), ("dataset", "ENGURU_KAGGLE_DATASET")):
            if os.environ.get(env):                    # the private planner has its own notebook
                override[key] = os.environ[env]
        cfg = _merge(cfg, {"kaggle": override})
        run_dir = _out(topic, args, kaggle=True)
        code = kaggle.run(topic, topic_settings, cfg, run_dir, open_page=False, quiet=True,
                          wait_minutes=CLOUD_WAIT_MINUTES)
    except Exception as exc:  # noqa: BLE001 - saved with its reason; the text stays out of the public log
        print(f"The cloud run stopped ({type(exc).__name__}); the reason is saved with the result.", flush=True)
        result = run_dir.parent / f".kaggle-{run_dir.name}" / "result"
        result.mkdir(parents=True, exist_ok=True)
        (result / "status.json").write_text(json.dumps({"status": "failed", "error": str(exc)[-2000:]}), encoding="utf-8")
        code = 1
    stage = run_dir.parent / f".kaggle-{run_dir.name}"
    if code != 0 and not _status(stage):
        (stage / "result").mkdir(parents=True, exist_ok=True)
        (stage / "result" / "status.json").write_text(json.dumps(
            {"status": "failed", "error": "The run stopped before it reached Kaggle's GPUs (see the Actions log)."}),
            encoding="utf-8")
    ok = code == 0
    key = os.environ.get("RESULTS_DEPLOY_KEY", "")
    if key.strip() or os.environ.get("RESULTS_REPO_URL"):
        try:
            folder = result_folder(args.name, run_dir, stage, ok, args.quick, Path("results") / run_dir.name)
            save_result(folder, f"enguru/{run_dir.name}", key, f"enguru: {args.name} ({'done' if ok else 'failed'})")
            print("Saved the result; research-results publishes it and emails the link", flush=True)
            return code
        except Exception as exc:  # noqa: BLE001 - fall back to the full email, so nothing is lost
            print(f"Could not save the result ({type(exc).__name__}): emailing it in full instead", flush=True)
    send(build_email(args.name, run_dir, stage, ok, sender, to), sender, to, password)
    print("Emailed the " + ("result" if ok else "failure report"), flush=True)
    return code


def pack(args) -> int:
    sys.stdout.write(pack_topics(args.files))
    return 0
