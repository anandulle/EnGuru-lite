"""Settings and the topic file.

Settings: defaults.yaml <- ./settings.yaml <- the topic file's `settings:` block. Secrets come only from the
environment (.env): any key that looks like a secret inside a YAML file stops the run, so a key can never end up in
a file you share or commit. Unknown keys stop the run too (a typo would otherwise be ignored silently).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

PACKAGE = Path(__file__).resolve().parent
SECRET_KEY = re.compile(r"(api[_-]?key|token|secret|password|passwd|bearer)$", re.I)
TOPIC_KEYS = {"topic", "context", "my_results", "my_results_file", "years", "seed_papers", "settings"}
RESULTS_SUFFIXES = {".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml"}
MAX_RESULTS_CHARS = 6000
EMPTY_LABEL = re.compile(r"^\s*[A-Za-z][\w /'-]{0,40}:\s*$")


class ConfigError(ValueError):
    """A problem in settings or the topic file, explained in words the user can act on."""


def _merge(base: dict, extra: dict, where: str, path: str = "") -> dict:
    out = dict(base)
    for key, value in (extra or {}).items():
        dotted = f"{path}{key}"
        if SECRET_KEY.search(str(key)):
            raise ConfigError(f"{where}: '{dotted}' looks like a secret. Put it in .env instead (see .env.example).")
        if key not in base:
            raise ConfigError(f"{where}: unknown setting '{dotted}'. Known: {', '.join(sorted(base))}")
        if isinstance(base[key], dict) and base[key]:
            if not isinstance(value, dict):
                raise ConfigError(f"{where}: '{dotted}' must be a block of settings")
            out[key] = _merge(base[key], value, where, dotted + ".")
        elif isinstance(base[key], dict):           # a free-form block (llm.extra_body): still no secrets inside
            _no_secrets(value, where, dotted + ".")
            out[key] = value
        else:
            out[key] = value
    return out


def _no_secrets(value, where: str, path: str) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if SECRET_KEY.search(str(k)):
                raise ConfigError(f"{where}: '{path}{k}' looks like a secret. Put it in .env instead.")
            _no_secrets(v, where, f"{path}{k}.")


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain key: value lines")
    return data


@dataclass
class Topic:
    topic: str
    context: str = ""
    my_results: str = ""
    years: int = 10
    seed_papers: list[str] = field(default_factory=list)
    source: Path | None = None

    def as_text(self) -> str:
        parts = [f"Research topic: {self.topic.strip()}"]
        if self.context.strip():
            parts.append(f"Context from the researcher: {self.context.strip()}")
        if self.my_results.strip():
            parts.append(f"The researcher's own results so far: {self.my_results.strip()}")
        return "\n".join(parts)


def load_topic(path: str | os.PathLike) -> tuple[Topic, dict]:
    """The topic and the settings block it carries."""
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise ConfigError(f"Topic file not found: {path}")
    data = _yaml(path)
    unknown = set(data) - TOPIC_KEYS
    if unknown:
        raise ConfigError(f"{path.name}: unknown key(s) {', '.join(sorted(unknown))}. Allowed: {', '.join(sorted(TOPIC_KEYS))}")
    topic = str(data.get("topic") or "").strip()
    if topic.lower().startswith("write your research question"):
        raise ConfigError(f"{path.name}: write your own question in 'topic' (it still holds the template text)")
    if not 10 <= len(topic) <= 2000:
        raise ConfigError(f"{path.name}: 'topic' must be a sentence or a short paragraph (10-2000 characters)")
    try:
        years = int(data.get("years") or 10)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{path.name}: 'years' must be a number") from exc
    if not 1 <= years <= 50:
        raise ConfigError(f"{path.name}: 'years' must be between 1 and 50")
    seeds = data.get("seed_papers") or []
    if not isinstance(seeds, list):
        raise ConfigError(f"{path.name}: 'seed_papers' must be a list of PMIDs or DOIs")
    my_results = str(data.get("my_results") or "")
    if data.get("my_results_file"):
        my_results = (my_results + "\n" + _read_results(path, str(data["my_results_file"]))).strip()
    return (Topic(topic=topic, context=_filled(data.get("context")), my_results=my_results, years=years,
                  seed_papers=[str(s).strip() for s in seeds if str(s).strip()], source=path),
            data.get("settings") or {})


def _filled(text) -> str:
    """The context without the template's unanswered labels (a line that is only "Label:")."""
    lines = str(text or "").splitlines()

    def unanswered(i: int) -> bool:                     # "Label:" with no answer before the next label or the end
        if not EMPTY_LABEL.match(lines[i]):
            return False
        nxt = next((ln for ln in lines[i + 1:] if ln.strip()), "")
        return not nxt or bool(EMPTY_LABEL.match(nxt)) or not nxt[:1].isspace() and not nxt.lstrip().startswith("-")
    return "\n".join(ln for i, ln in enumerate(lines) if not unanswered(i)).strip()


def _read_results(topic_path: Path, name: str) -> str:
    """Your own results from a file in your project (read fresh on every run), as plain text."""
    path = (topic_path.parent / Path(name).expanduser()).resolve()
    if path.suffix.lower() not in RESULTS_SUFFIXES:
        raise ConfigError(f"my_results_file must be a text file ({', '.join(sorted(RESULTS_SUFFIXES))}): {path}")
    if not path.is_file():
        raise ConfigError(f"my_results_file not found: {path}")
    text = path.read_text(encoding="utf-8", errors="replace")
    return text[:MAX_RESULTS_CHARS] + ("\n[... cut]" if len(text) > MAX_RESULTS_CHARS else "")


def load_settings(topic_settings: dict | None = None, root: Path | None = None) -> dict:
    root = root or Path.cwd()
    load_dotenv(root / ".env", override=False)
    cfg = _yaml(PACKAGE / "defaults.yaml")
    user = root / "settings.yaml"
    if user.is_file():
        cfg = _merge(cfg, _yaml(user), "settings.yaml")
    if topic_settings:
        cfg = _merge(cfg, topic_settings, "topic file settings")
    llm = cfg["llm"]
    if llm["provider"] not in ("ollama", "openai"):
        raise ConfigError("llm.provider must be 'ollama' or 'openai'")
    for block, key, low in (("search", "max_papers", 10), ("read", "max_papers", 5), ("llm", "concurrency", 1),
                            ("hypothesis", "candidates", 2)):
        if not isinstance(cfg[block][key], int) or cfg[block][key] < low:
            raise ConfigError(f"{block}.{key} must be a whole number of at least {low}")
    return cfg


def secrets() -> dict:
    """Secrets from the environment only. Never written to disk by EnGuru-lite, never logged."""
    return {"ncbi_api_key": os.environ.get("NCBI_API_KEY", "").strip(),
            "contact_email": os.environ.get("ENGURU_CONTACT_EMAIL", "").strip()}


def llm_api_key(cfg: dict) -> str:
    name = cfg["llm"].get("api_key_env") or ""
    return os.environ.get(name, "").strip() if name else ""
