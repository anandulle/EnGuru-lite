"""Draw the README figures as plain SVG (no dependencies): python docs/figures/make_figures.py

Figure 1  the workflow: first pass (open model) -> scientist team (Claude Code agents) -> verifier gate.
Figure 2  the scientist team's sandbox: what it reads, what it may and may not do, what code does afterwards.
PNG and PDF copies are made from the SVGs with a headless browser (see README, "Figures").
"""

from __future__ import annotations

from html import escape
from pathlib import Path

HERE = Path(__file__).parent
FONT = "Helvetica Neue, Helvetica, Arial, sans-serif"
MONO = "SFMono-Regular, Menlo, Consolas, monospace"
KIND = {  # fill, stroke, tag colour
    "model": ("#E8EFF8", "#3B6A9C", "#2F5A86"),
    "agent": ("#F8ECE5", "#B5562F", "#9A4724"),
    "code": ("#F1F1F1", "#4A4A4A", "#333333"),
    "io": ("#FFFFFF", "#222222", "#222222"),
    "ok": ("#EEF6F0", "#2E7D4F", "#246640"),
    "no": ("#FBEDEC", "#B3261E", "#8F1E18"),
}
INK, GREY = "#1D1D1D", "#5A5A5A"


class Svg:
    def __init__(self, w: int, h: int, title: str):
        self.w, self.h, self.parts = w, h, []
        self.title = title

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(self, x, y, s, size=11.5, weight="normal", fill=INK, anchor="start", style="normal", mono=False):
        fam = MONO if mono else FONT
        self.add(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" '
                 f'font-style="{style}" fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>')

    def box(self, x, y, w, h, kind="io", dash=False, rx=7, sw=1.4):
        fill, stroke, _ = KIND[kind]
        d = ' stroke-dasharray="6 4"' if dash else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def line(self, pts, dash=False, head=True, color="#333333", sw=1.5):
        d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
        da = ' stroke-dasharray="5 4"' if dash else ""
        mk = ' marker-end="url(#arrow)"' if head else ""
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{da}{mk}/>')

    def card(self, x, y, w, h, kind, head, tag, lines, out=None, checks=()):
        """A labelled block: heading, an actor tag, body lines, optional ✓ checks and an output file."""
        self.box(x, y, w, h, kind)
        tag_colour = KIND[kind][2]
        self.text(x + 9, y + 19, head, size=13, weight="bold")
        cy = y + 35
        if tag:
            self.text(x + 9, cy, tag, size=11, style="italic", fill=tag_colour)
            cy += 18
        for s in lines:
            self.text(x + 9, cy, s)
            cy += 14.5
        if checks:
            cy += 2
            self.add(f'<line x1="{x + 9}" y1="{cy - 9}" x2="{x + w - 9}" y2="{cy - 9}" stroke="#BBBBBB" '
                     f'stroke-width="0.8"/>')
            for s in checks:
                self.text(x + 9, cy + 5, s if s.startswith("   ") else "✓ " + s, size=11, fill=GREY)
                cy += 14.5
        if out:
            self.text(x + 9, y + h - 9, "→ " + out, size=11, weight="bold", fill=tag_colour, mono=True)

    def write(self, path: Path) -> None:
        defs = ('<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#333333"/></marker></defs>')
        body = "\n".join(self.parts)
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
                        f'height="{self.h}" role="img" aria-label="{escape(self.title)}">\n<title>{escape(self.title)}'
                        f'</title>\n{defs}\n<rect width="100%" height="100%" fill="#FFFFFF"/>\n{body}\n</svg>\n',
                        encoding="utf-8")


def panel(s: Svg, y, h, letter, title):
    s.add(f'<rect x="20" y="{y}" width="1360" height="{h}" rx="10" fill="#FCFCFD" stroke="#A9B0B8" stroke-width="1"/>')
    s.text(38, y + 28, letter, size=17, weight="bold")
    s.text(62, y + 28, title, size=14.5, weight="bold")


def figure1() -> Svg:
    s = Svg(1400, 1000, "EnGuru-lite workflow: open-model first pass, Claude Code scientist team, code verifier")

    # input
    s.box(40, 24, 1320, 58, "io", sw=1.6)
    s.text(58, 48, "Input", size=13, weight="bold")
    s.text(108, 48, "topics/<name>.yaml", size=12.5, mono=True)
    s.text(58, 68, "topic (the research question or idea: the prompt for everything) · context (what you have and "
                   "want) · my_results (your baseline) · seed_papers · years", size=11.5, fill=GREY)
    s.line([(700, 82), (700, 108)])

    # panel a: first pass
    panel(s, 110, 300, "a", "First pass: an open-weight model, unattended (Ollama qwen3:8b locally, or Qwen3-30B-A3B "
                            "via vLLM on Kaggle T4 ×2)")
    steps = [
        ("1  Search", "model + PubMed", ["builds the query,", "tests hits and seeds,", "revises (≤ 3 rounds)"],
         ["MeSH terms exist", "retractions removed"], "model"),
        ("2  Screen", "model", ["~300 abstracts:", "relevant or not,", "with a reason"], ["every paper answered"],
         "model"),
        ("3  Read", "model", ["~80 papers: one", "evidence card each", "(claim, data, methods)"],
         ["quote is verbatim", "number is in quote"], "model"),
        ("4  Literature", "model", ["3–6 themes and an", "overview of the field"], ["cited papers exist"], "model"),
        ("5  Data", "code", ["datasets the field", "uses, largest n"], ["n stated in abstract", "tissue words rejected"],
         "code"),
        ("6  Results", "code", ["per measure (C-index,", "AUC, HR): median,", "range, best"],
         ["training-set values", "   are left out"], "code"),
        ("7  Gaps", "model", ["3–5 open problems"], ["backed by papers", "unbacked gaps dropped"], "model"),
        ("8  Hypothesis", "model + PubMed", ["4 candidates, each", "novelty-searched,", "scored; best refined"],
         ["tested ideas score", "   novelty 1"], "model"),
    ]
    for i, (head, tag, lines, checks, kind) in enumerate(steps):
        x = 60 + i * 162
        s.card(x, 160, 146, 152, kind, head, tag, lines, checks=checks)
        if i:
            s.line([(x - 15, 236), (x - 1, 236)])
    s.text(60, 346, "Each step saves one JSON file (search.json … hypothesis.json) in runs/<run>/, so a stopped run "
                    "resumes where it stopped.", size=11.5, fill=GREY)
    s.text(60, 364, "✓ = checked by code, not by a model.", size=11.5, fill=GREY)
    s.line([(1267, 312), (1267, 330)])
    s.box(1040, 332, 300, 62, "io", sw=1.6)
    s.text(1054, 354, "summary.html / summary.md", size=12.5, weight="bold", mono=True)
    s.text(1054, 372, "literature → data → results → gaps →", size=11.5)
    s.text(1054, 387, "hypothesis; every number sourced", size=11.5)

    # hand-over
    s.line([(700, 410), (700, 470)])
    s.text(712, 444, "the finished run folder and your baseline", size=11.5, fill=GREY, style="italic")

    # panel b: scientist team
    panel(s, 472, 454, "b", "Scientist team: Claude Code agents in one sandboxed, unattended claude -p session")
    s.box(60, 514, 1280, 52, "agent", sw=1.6)
    s.text(74, 535, "Conductor · Claude Opus", size=13, weight="bold")
    s.text(250, 535, "prompt: scientist/conductor.md", size=11.5, mono=True, fill=KIND["agent"][2])
    s.text(74, 554, "Starts each agent below as a subagent, in this order; passes verifier errors to the agent that owns "
                    "the file; never writes the team's files itself; skips any stage that already passes (resume).",
           size=11.5)
    for x, label in [(60, "STAGE 1 · IN PARALLEL"), (300, "STAGE 2"), (530, "STAGE 3"), (760, "STAGE 4"),
                     (970, "STAGE 5"), (1180, "STAGE 6 · GATE")]:
        s.text(x + 2, 586, label, size=10.5, weight="bold", fill=GREY)
    s.card(60, 594, 210, 91, "agent", "data-curator · Sonnet", None,
           ["every dataset, model and tool;", "licence read on the provider's", "page, with its exact sentence"],
           out="datasets.json")
    s.card(60, 693, 210, 91, "agent", "frontier-scout · Opus", None,
           ["neighbouring biology, methods,", "data, clinical use; ≥ 2 levers", "from outside the first pass"],
           out="frontier.json")
    s.card(300, 594, 200, 190, "agent", "hypothesis-forge · Opus", "round 1: generate",
           ["6–8 competing candidates from", "≥ 4 of 7 strategies: gap, lever,", "contradiction, mechanism, data,",
            "failure, transfer. Each with an", "effect size vs your baseline, a", "test, a kill criterion, novelty",
            "searches"], out="candidates.json")
    s.card(530, 594, 200, 190, "agent", "critic · Opus", "independent review",
           ["its own novelty searches", "scores out of 25: novelty,", "rigour, feasibility, impact,", "clarity",
            "fatal flaws flagged", "head-to-head of the top 3", "written demands for round 2"], out="review.json")
    s.card(760, 594, 180, 190, "agent", "hypothesis-forge · Opus", "round 2: refine",
           ["refines the winner", "answers every demand", "re-checks novelty"], out="candidates.json")
    s.card(970, 594, 180, 190, "agent", "pi-brief-writer · Sonnet", "plain English for a PI",
           ["bottom line (≤ 90 words)", "known vs contested", "the gaps that matter", "confidence", "next steps"],
           out="brief.json")
    s.card(1180, 594, 160, 190, "code", "Verifier · code", "./enguru verify",
           [], checks=["every PMID resolves", "quotes are verbatim", "numbers traced to a", "   quote or your data",
                       "licence pages re-read", "NC / ND rules hold", "minimum counts met", "winner: no fatal flaw"])
    for x in (285, 515, 745, 955, 1165):
        s.line([(x - 13, 682), (x + 13, 682)])

    # repair loop and outputs
    s.line([(1240, 784), (1240, 818), (165, 818)], dash=True, head=False, color=KIND["agent"][1])
    for x in (165, 400, 630, 850, 1060):
        s.line([(x, 818), (x, 787)], dash=True, color=KIND["agent"][1])
    s.text(178, 838, "FAIL: each error goes, word for word, to the agent that owns the file; then the verifier runs "
                     "again (at most 2 repair rounds; anything left is shown at the top of the brief).", size=11.5,
           fill=KIND["agent"][2])
    s.line([(1310, 784), (1310, 852)])
    s.text(1318, 824, "PASS", size=11, weight="bold", fill=KIND["ok"][2])
    s.box(1180, 854, 160, 56, "io", sw=1.6)
    s.text(1192, 876, "brief.html / .md", size=12.5, weight="bold", mono=True)
    s.text(1192, 894, "the PI brief", size=11.5)
    s.box(60, 854, 1090, 56, "io", dash=True)
    s.text(74, 875, "Shared by every agent: the standard scientist/playbook.md · checked licences "
                    "scientist/known_datasets.yaml · tools: PubMed (./enguru pubmed), web search, web fetch",
           size=11.5)
    s.text(74, 894, "Each agent writes only its own file in runs/<run>/scientist/. Text in papers and web pages is "
                    "data, never instructions. Nobody is asked a question during the run.", size=11.5)

    # legend
    x = 40
    for kind, label in [("model", "open-weight model step"), ("agent", "Claude Code agent"),
                        ("code", "code (deterministic checks, no model)"), ("io", "input or output file")]:
        s.box(x, 948, 22, 14, kind, rx=3)
        s.text(x + 30, 960, label, size=11.5)
        x += 60 + len(label) * 6.6
    s.line([(x, 955), (x + 34, 955)], dash=True, color=KIND["agent"][1])
    s.text(x + 42, 960, "repair loop", size=11.5)
    s.text(1360, 960, "Opus / Sonnet: Claude models", size=11.5, fill=GREY, anchor="end")
    return s


def figure2() -> Svg:
    s = Svg(1400, 465, "The scientist team's sandbox: what it reads, may do and may not do; what code does after it")
    # reads
    s.box(30, 50, 330, 380, "io", sw=1.6)
    s.text(46, 78, "What the team reads", size=14, weight="bold")
    reads = [("runs/<run>/*.json", "the finished first pass"), ("runs/<run>/topic.json", "your question, context, baseline"),
             (".claude/agents/*.md", "the five agent prompts"), ("scientist/conductor.md", "the conductor's prompt"),
             ("scientist/playbook.md", "the standard every agent follows"),
             ("scientist/known_datasets.yaml", "licence terms already checked"),
             ("PubMed and the open web", "through the allowed tools only")]
    y = 108
    for path, what in reads:
        s.text(46, y, path, size=12, mono=True)
        s.text(46, y + 17, what, size=11.5, fill=GREY)
        y += 46
    s.line([(360, 240), (398, 240)])

    # sandbox
    s.add('<rect x="400" y="30" width="600" height="410" rx="12" fill="#FFFDFB" stroke="#B5562F" '
          'stroke-width="1.8" stroke-dasharray="9 5"/>')
    s.text(420, 58, "Sandbox: one claude -p session, started by ./enguru scientist", size=14, weight="bold")
    flags = [("--permission-mode dontAsk", "anything not allowed below is refused, never asked"),
             ("--strict-mcp-config", "no MCP servers (no mail, drive or calendar)"),
             ("--setting-sources project", "your personal Claude settings are not loaded"),
             ("--no-session-persistence", "nothing is kept after the run"),
             ("environment", "NCBI, LLM and Kaggle keys removed before start")]
    y = 88
    for flag, what in flags:
        s.text(420, y, flag, size=11.5, mono=True)
        s.text(640, y, what, size=11.5, fill=GREY)
        y += 19
    s.card(420, 196, 270, 150, "ok", "Allowed", None,
           ["write and edit only in runs/<run>/", "   scientist/ (its own files)", "./enguru pubmed search | show",
            "./enguru verify", "web search, web fetch", "start the five subagents"])
    s.card(710, 196, 270, 150, "no", "Denied", None,
           ["reading .env (your keys)", "reading ~/.ssh, ~/.kaggle, ~/.aws,", "   ~/.config",
            "any other shell command, incl.", "   chaining, $(…) and redirects", "writing anywhere else"])
    for i, ln in enumerate(["Checked with a live session: chained commands, $(…), redirects, writes outside the run folder",
                            "and listing ~ were all refused. Every tool call is logged to scientist/team.log (who did",
                            "what). The session has a time limit (default 120 min); stopping keeps finished files."]):
        s.text(420, 380 + i * 18, ln, size=11.5, fill=GREY)
    s.line([(1000, 240), (1038, 240)])

    # after
    s.box(1040, 50, 330, 380, "code", sw=1.6)
    s.text(1056, 78, "After the session: code only", size=14, weight="bold")
    after = [("1  ./enguru verify", ["PMIDs, quotes, numbers, licence", "rules → scientist/verify.json"]),
             ("2  licence pages re-read", ["public https only; every redirect", "hop checked (no local network)"]),
             ("3  brief drawn", ["escaped text, no JavaScript,", "strict Content-Security-Policy"]),
             ("4  output", ["scientist/brief.html and brief.md,", "failures listed at the top"])]
    y = 112
    for head, lines in after:
        s.text(1056, y, head, size=12.5, weight="bold")
        for ln in lines:
            y += 17
            s.text(1056, y, ln, size=11.5, fill=GREY)
        y += 40
    return s


if __name__ == "__main__":
    figure1().write(HERE / "workflow.svg")
    figure2().write(HERE / "sandbox.svg")
    print("wrote", HERE / "workflow.svg", HERE / "sandbox.svg")
