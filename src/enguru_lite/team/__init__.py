"""The scientist team: Claude Code agents that turn a finished first-pass run into a PI brief.

Each agent (.claude/agents/) owns one JSON file in <run>/scientist/. This package is the Python side:

    pubmed_tool  ./enguru pubmed      the agents' PubMed tool (every PMID they cite is seen through it)
    checks       per-file rules       shapes, licence logic, strategies, scores
    claims       quotes and numbers   every quote verbatim in its abstract, every number in a quote
    terms        licence pages        re-read each provider page (public https only) for the quoted terms
    verify       ./enguru verify      all of the above, plus every PMID resolved in PubMed
    page         ./enguru brief       brief.html / brief.md from the files
    launch       ./enguru scientist   the sandboxed `claude -p` run
"""

from __future__ import annotations

import json
from pathlib import Path

from enguru_lite.config import PACKAGE

ROOT = PACKAGE.parent.parent                      # the repo: holds scientist/ and .claude/agents/


STAGES = ["datasets", "frontier", "candidates", "review", "brief"]


REDO = {"datasets": ["datasets", "candidates", "review", "brief"], "frontier": ["frontier", "candidates", "review", "brief"],
        "candidates": ["candidates", "review", "brief"], "review": ["candidates", "review", "brief"], "brief": ["brief"]}


OWNER = {"datasets": "data-curator", "frontier": "frontier-scout", "candidates": "hypothesis-forge",
         "review": "critic", "brief": "pi-brief-writer"}


def load(path: Path):
    """(data, None) or (None, the problem)."""
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "file missing"
    except json.JSONDecodeError as exc:
        return None, f"not valid JSON ({exc})"
