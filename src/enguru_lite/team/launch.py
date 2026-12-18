"""./enguru scientist runs/<run>: run the team unattended in a locked-down `claude -p` session.

The session loads no MCP servers (no mail or drive) and only project settings, in permission mode dontAsk: anything
not allowed is refused. Allowed: writing in <run>/scientist/, `./enguru pubmed` and `./enguru verify`, web search and
fetch. Reading .env (and ~/.ssh, ~/.kaggle, ~/.aws, ~/.config) is denied, and the secrets are removed from its
environment. Afterwards code verifies the files and draws the page.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from enguru_lite.team import REDO, ROOT
from enguru_lite.team.page import render
from enguru_lite.team.verify import verify

SECRET_ENV = ("NCBI_API_KEY", "ENGURU_CONTACT_EMAIL", "LLM_API_KEY", "KAGGLE_KEY", "KAGGLE_API_TOKEN")


def find_claude(configured: str = "") -> str | None:
    for c in (configured, shutil.which("claude"), str(Path.home() / ".local/bin/claude"), "/opt/homebrew/bin/claude",
              "/usr/local/bin/claude"):
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return c
    return None


def team_settings(run: Path) -> dict:
    sci = run.resolve() / "scientist"
    home = Path.home()
    return {"permissions": {
        "allow": [f"Edit(//{str(sci).lstrip('/')}/**)", "Bash(./enguru pubmed:*)", "Bash(./enguru verify:*)",
                  f"Bash({ROOT.resolve()}/enguru pubmed:*)", f"Bash({ROOT.resolve()}/enguru verify:*)",
                  f"Bash(cd {ROOT.resolve()})", "WebSearch", "WebFetch", "Agent", "Task"],
        "deny": [f"Read(//{str(ROOT.resolve() / '.env').lstrip('/')})", f"Read(//{str(home).lstrip('/')}/.kaggle/**)",
                 f"Read(//{str(home).lstrip('/')}/.ssh/**)", f"Read(//{str(home).lstrip('/')}/.aws/**)",
                 f"Read(//{str(home).lstrip('/')}/.config/**)"]},
        "env": {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}}


def _say(log, text: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {text}"
    print(line, flush=True)
    log.write(line + "\n")
    log.flush()


def _event(ev: dict, names: dict, log) -> dict | None:
    """Print a one-line trace of what the team does; return the final result event."""
    if ev.get("type") == "result":
        return ev
    if ev.get("type") != "assistant":
        return None
    who = names.get(ev.get("parent_tool_use_id"), "conductor")
    for b in (ev.get("message") or {}).get("content") or []:
        if b.get("type") != "tool_use":
            continue
        name, inp = b.get("name"), b.get("input") or {}
        if name in ("Agent", "Task"):
            names[b.get("id")] = inp.get("subagent_type") or "agent"
            _say(log, f"{who:>16} -> starts {names[b.get('id')]}: {str(inp.get('description', ''))[:70]}")
        elif name in ("Write", "Edit"):
            _say(log, f"{who:>16}    writes {Path(str(inp.get('file_path', ''))).name}")
        elif name == "Bash":
            _say(log, f"{who:>16}    {str(inp.get('command', ''))[:110]}")
        elif name == "WebSearch":
            _say(log, f"{who:>16}    web search: {str(inp.get('query', ''))[:90]}")
        elif name == "WebFetch":
            _say(log, f"{who:>16}    reads {str(inp.get('url', ''))[:100]}")
    return None


def run_team(args, cfg: dict) -> int:
    run = Path(args.run_dir).expanduser()
    need = ["topic", "search", "read", "literature", "results", "gaps", "hypothesis"]
    missing = [n for n in need if not (run / f"{n}.json").exists()]
    if missing:
        print(f"{run} is not a finished first-pass run (missing: {', '.join(missing)}). Run ./enguru run or kaggle first.")
        return 1
    sc = cfg["scientist"]
    claude = find_claude(sc.get("claude_bin") or "")
    if not claude:
        print("Claude Code is not installed: https://docs.claude.com/en/docs/claude-code (then run 'claude' once to log in).")
        return 1
    sci = run / "scientist"
    sci.mkdir(mode=0o700, exist_ok=True)
    if args.redo:                                    # the stage and what depends on it (frontier and datasets are independent)
        for later in REDO[args.redo]:
            (sci / f"{later}.json").unlink(missing_ok=True)
    settings = sci / ".team-settings.json"
    settings.write_text(json.dumps(team_settings(run), indent=1), encoding="utf-8")
    try:
        rel = run.resolve().relative_to(ROOT.resolve())
    except ValueError:
        rel = run.resolve()
    prompt = (ROOT / "scientist" / "conductor.md").read_text(encoding="utf-8").replace("{RUN}", str(rel))
    cmd = [claude, "-p", prompt, "--setting-sources", "project", "--settings", str(settings), "--strict-mcp-config",
           "--permission-mode", "dontAsk", "--model", args.model or sc["model"], "--output-format", "stream-json",
           "--verbose", "--no-session-persistence"]
    if rel.is_absolute():
        cmd += ["--add-dir", str(rel)]
    env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV}
    limit = (args.minutes or sc["max_minutes"]) * 60
    result, names, start = None, {}, time.monotonic()
    with (sci / "team.log").open("a", encoding="utf-8") as log:
        _say(log, f"Scientist team on {rel} (model {args.model or sc['model']}, at most {limit // 60} min)")
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,  # noqa: S603
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
        try:
            for line in proc.stdout:
                if time.monotonic() - start > limit:
                    _say(log, "Time limit reached: stopping the team (finished files are kept; run again to resume).")
                    proc.terminate()
                    break
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    if line.strip():
                        _say(log, f"  {line.strip()[:200]}")
                    continue
                result = _event(ev, names, log) or result
        except KeyboardInterrupt:
            proc.terminate()
            _say(log, "Stopped. Run the same command again to resume: finished files are kept.")
            return 130
        proc.wait()
        if result:
            cost = result.get("total_cost_usd")
            cost_txt = f", ~${cost:.2f} API-equivalent" if cost else ""
            _say(log, f"Team finished in {result.get('duration_ms', 0) / 60000:.1f} min, "
                      f"{result.get('num_turns', '?')} turns{cost_txt}: {str(result.get('result', '')).strip()[:200]}")
        res = verify(run)
        (sci / "verify.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        out = render(run)
        _say(log, f"Verifier: {'PASS' if res['ok'] else 'FAIL'} ({len(res['errors'])} errors, "
                  f"{len(res['warnings'])} warnings, {len(res['refs'])} PMIDs resolved)")
        if out:
            _say(log, f"Brief: {out.resolve()}")
    return 0 if res["ok"] else 1
