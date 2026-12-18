"""Runs on Kaggle (GPU T4 x2): serve the model with vLLM, run the EnGuru-lite workflow against it, pack the results.

Adapted from EnGuru's proven Kaggle worker. Standard library only (it starts before anything is installed).
The job folder (ENGURU_JOB) holds: job.json (token, models, vLLM version, time limit), code.zip (enguru_lite),
topic.yaml (the topic with its settings, the model server already filled in) and, to continue a run, run.zip.

Every status change is printed as "ENGURU_STATUS {json}" for the laptop, which follows the live log.
Set ENGURU_DRY_RUN_SERVER=<OpenAI-compatible URL> to rehearse the whole job without a GPU or vLLM.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

JOB = Path(os.environ.get("ENGURU_JOB", "."))
VLLM_LOG = Path("/tmp/vllm.log")
STARTED = time.monotonic()
SETTINGS: dict = {}
status: dict = {"status": "started", "phase": "install"}
STEP = re.compile(r"^\d\d:\d\d:\d\d (\w+)\s+running")


def minutes() -> float:
    return round((time.monotonic() - STARTED) / 60, 1)


def log(message: str) -> None:
    print(f"[{minutes():5.1f} min] {message}", flush=True)


def save(**changes) -> None:
    status.update(changes, minutes=minutes())
    (JOB / "status.json").write_text(json.dumps(status, indent=1))
    print("ENGURU_STATUS " + json.dumps(status), flush=True)


def on_kaggle() -> bool:
    return Path("/kaggle").exists()


# --- GPUs and the model server --------------------------------------------------------------------------

def list_gpus() -> list[dict]:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,compute_cap", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        try:
            gpus.append({"name": parts[0], "mib": int(float(parts[1])), "cc": float(parts[2])})
        except (ValueError, IndexError):
            continue
    return gpus


def vllm_command(model: dict, gpus: list[dict]) -> list[str]:
    cmd = [sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--model", model["name"],
           "--served-model-name", model["name"], "--max-model-len", str(model["max_model_len"]),
           "--gpu-memory-utilization", "0.90", "--host", "127.0.0.1", "--port", "8000",
           "--tensor-parallel-size", str(len(gpus)), "--max-num-seqs", str(max(4, 2 * model.get("concurrency", 4)))]
    if min(g["cc"] for g in gpus) < 8.0:                     # T4: no bfloat16
        cmd += ["--dtype", "half"]
    return cmd


def smoke_test(model: str) -> str | None:
    body = json.dumps({"model": model, "temperature": 0, "max_tokens": 50,
                       "chat_template_kwargs": {"enable_thinking": False},
                       "messages": [{"role": "user", "content": 'Answer with exactly this JSON: {"ok": true}'}]})
    req = urllib.request.Request("http://127.0.0.1:8000/v1/chat/completions", data=body.encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        answer = json.loads(urllib.request.urlopen(req, timeout=300).read())["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001
        return f"test request failed: {exc}"
    return None if "ok" in answer.lower() else f"unexpected answer: {answer[:200]}"


def stop_server(server) -> None:
    if server is not None and server.poll() is None:
        for sig, grace in ((signal.SIGTERM, 30), (signal.SIGKILL, 5)):
            try:
                os.killpg(server.pid, sig)
                server.wait(timeout=grace)
                break
            except (ProcessLookupError, PermissionError):
                break
            except subprocess.TimeoutExpired:
                continue
    if on_kaggle():
        for pattern in ("vllm.entrypoints", "VllmWorker", "ray::"):
            subprocess.run(["pkill", "-9", "-f", pattern], check=False, capture_output=True)


def start_server(model: dict, gpus: list[dict]):
    log(f"Starting vLLM with {model['name']} on {len(gpus)} GPU(s) (downloads the weights the first time)")
    save(phase="model", model=model["name"])
    server = subprocess.Popen(vllm_command(model, gpus), stdout=VLLM_LOG.open("w"), stderr=subprocess.STDOUT,
                              start_new_session=True)
    deadline = time.monotonic() + 40 * 60
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("vLLM stopped while starting:\n" + VLLM_LOG.read_text()[-3000:])
        try:
            urllib.request.urlopen("http://127.0.0.1:8000/v1/models", timeout=5)
        except OSError:
            time.sleep(10)
            continue
        problem = smoke_test(model["name"])
        if problem:
            stop_server(server)
            raise RuntimeError(problem)
        log(f"Model ready: {model['name']}")
        return server
    stop_server(server)
    raise RuntimeError("vLLM did not become ready within 40 minutes")


def serve_best(models: list[dict], gpus: list[dict]):
    errors = []
    for model in models:
        try:
            return start_server(model, gpus), model
        except RuntimeError as exc:
            errors.append(f"{model['name']}: {str(exc)[-600:]}")
            log(f"{model['name']} could not run here; trying the next one. {str(exc)[-300:]}")
            stop_server(None)
            time.sleep(15)
            cache = Path(os.environ.get("HF_HOME", Path.home() / ".cache/huggingface")) / "hub"
            for folder in cache.glob(f"models--{model['name'].replace('/', '--')}"):
                shutil.rmtree(folder, ignore_errors=True)        # free the disk for the next model
    raise RuntimeError("No model could run on this GPU:\n" + "\n".join(errors))


# --- the workflow -----------------------------------------------------------------------------------------

def _shallowest(marker: str) -> Path | None:
    hits = sorted(JOB.rglob(marker), key=lambda p: len(p.parts))
    return hits[0] if hits else None


def unpack(code_dir: Path) -> Path:
    """The code and the earlier run, from code.zip / run.zip, or from the folders Kaggle makes of them (Kaggle
    unpacks zip files in a dataset by itself)."""
    shutil.rmtree(code_dir, ignore_errors=True)
    if (JOB / "code.zip").exists():
        with zipfile.ZipFile(JOB / "code.zip") as z:
            z.extractall(code_dir)
    else:
        init = _shallowest("enguru_lite/__init__.py")
        if init is None:
            raise RuntimeError("the job has no enguru_lite code (code.zip)")
        shutil.copytree(init.parent, code_dir / "enguru_lite")
    run = JOB / "run"
    if (JOB / "run.zip").exists():                            # continue an earlier run: finished steps are kept
        with zipfile.ZipFile(JOB / "run.zip") as z:
            z.extractall(run)
    else:
        found = _shallowest("search.json")
        if found is not None and found.parent != run and code_dir not in found.parents:
            shutil.copytree(found.parent, run, dirs_exist_ok=True)
    return run


def topic_for(model: dict, base_url: str) -> Path:
    """topic.yaml with the model that actually started (json is plain text: valid YAML)."""
    topic = json.loads((JOB / "topic.json").read_text())
    llm = topic.setdefault("settings", {}).setdefault("llm", {})
    llm.update(provider="openai", base_url=base_url, model=model["name"], concurrency=model.get("concurrency", 4),
               json_mode=False, extra_body={"chat_template_kwargs": {"enable_thinking": False}}, api_key_env="")
    out = JOB / "topic.used.yaml"
    out.write_text(json.dumps(topic, indent=1))
    return out


def run_workflow(code_dir: Path, run: Path, topic: Path) -> int:
    limit = SETTINGS["max_minutes"] - minutes() - 5
    log(f"Running EnGuru-lite (time limit {limit:.0f} min)")
    save(status="running", phase="search")
    env = {**os.environ, "PYTHONPATH": str(code_dir)}
    proc = subprocess.Popen([sys.executable, "-m", "enguru_lite", "run", str(topic), "--out", str(run)],
                            cwd=str(JOB), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.monotonic() + limit * 60
    for line in proc.stdout:
        print(line, end="", flush=True)
        if m := STEP.search(line):
            save(phase=m.group(1))
        if time.monotonic() > deadline:
            log("Time limit reached: stopping; finished steps are saved, the next session continues")
            proc.terminate()
            proc.wait(timeout=60)
            return 3
    return proc.wait()


def main() -> None:
    code_dir = Path("/tmp/enguru_lite_code")
    if os.environ.get("ENGURU_DRY_RUN_SERVER"):              # rehearsal: no GPU, no vLLM
        run = unpack(code_dir)
        model = {"name": os.environ.get("ENGURU_DRY_RUN_MODEL", "qwen3:8b"), "concurrency": 2}
        save(status="running", gpu="dry run", model=model["name"])
        code = run_workflow(code_dir, run, topic_for(model, os.environ["ENGURU_DRY_RUN_SERVER"]))
    else:
        gpus = list_gpus()
        total = sum(g["mib"] for g in gpus)
        models = [m for m in SETTINGS["models"] if total >= m.get("min_gpu_mib", 0)]
        if not models:
            got = ", ".join(f"{g['name']} ({g['mib']} MiB)" for g in gpus) or "no GPU"
            raise RuntimeError(f"Kaggle gave this session {got}: too small. It must run on 'GPU T4 x2'.")
        log("GPUs: " + "; ".join(f"{g['name']} {g['mib']} MiB" for g in gpus))
        save(status="running", gpu=", ".join(g["name"] for g in gpus))
        log(f"Installing vLLM {SETTINGS['vllm_version']} (a few minutes)")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", f"vllm=={SETTINGS['vllm_version']}",
                        "httpx", "pyyaml", "jinja2", "python-dotenv"], check=True)
        run = unpack(code_dir)
        server, model = serve_best(models, gpus)
        try:
            code = run_workflow(code_dir, run, topic_for(model, "http://127.0.0.1:8000/v1"))
        finally:
            stop_server(server)
    outcome = {0: "done", 3: "time limit reached"}.get(code, "failed")
    save(status=outcome, **({} if code in (0, 3) else {"error": f"the workflow stopped (exit code {code}); see the log"}))


def finish() -> None:
    if VLLM_LOG.exists():
        (JOB / "vllm.log.txt").write_text(VLLM_LOG.read_text()[-20000:])
    log(f"Finished: {status['status']}")
    with zipfile.ZipFile(JOB.parent / "result.zip", "w", zipfile.ZIP_DEFLATED) as z:   # one file to download
        for path in sorted(JOB.rglob("*")):
            if path.is_file() and path.suffix != ".zip" and path.name != "worker.py":
                z.write(path, path.relative_to(JOB))
    for name in ("run", "code.zip", "run.zip"):                 # only result.zip stays as the session's output
        target = JOB / name
        shutil.rmtree(target, ignore_errors=True) if target.is_dir() else target.unlink(missing_ok=True)
    log("Results packed in result.zip")
    if on_kaggle() and not os.environ.get("ENGURU_DRY_RUN_SERVER"):
        stop_server(None)
        log("Ending the Kaggle session (frees the GPUs)")
        sys.stdout.flush()
        os._exit(0)


if __name__ == "__main__":
    SETTINGS.update(json.loads((JOB / "job.json").read_text()))
    if on_kaggle():
        os.environ.setdefault("HF_HOME", "/tmp/hf")           # weights outside the session's output
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - recorded for the laptop
        save(status="failed", error=str(exc)[-2000:])
        log(f"FAILED: {exc}")
    finally:
        finish()
