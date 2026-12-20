# EnGuru-lite

**An agentic workflow that turns one research question into a checked literature map, a dataset table with licence
terms read at the source, and a ranked, testable hypothesis, written up as a five-minute brief for a PI.**

You write the question in a YAML file. An open-weight model reads the literature. A team of five Claude Code agents
then builds on that reading, argues and refines, and writes the brief. Code, not a model, checks every PMID, quote,
number and licence before the brief is drawn. Nobody needs to watch the run.

<p align="center">
  <img src="docs/figures/workflow.svg" alt="EnGuru-lite workflow: (a) an open-model first pass of eight steps from PubMed search to a first hypothesis; (b) a scientist team of Claude Code agents (data-curator and frontier-scout in parallel, hypothesis-forge round 1, critic, hypothesis-forge round 2, pi-brief-writer) under a conductor, gated by a code verifier with a repair loop" width="100%">
</p>

**Figure 1. The EnGuru-lite workflow.** **(a)** First pass. An open-weight model (Qwen3-8B locally through Ollama, or
Qwen3-30B-A3B on Kaggle's free T4 ×2 GPUs) searches PubMed, screens and reads the papers, and proposes a first
hypothesis. Grey steps are plain code. Each ✓ is a check made by code, not by a model. **(b)** Scientist team. A
conductor agent runs five Claude Code subagents in a fixed order. Each agent writes one JSON file. A code verifier
gates the result; any failure is sent back, word for word, to the agent that owns the file (at most two repair
rounds). Vector versions for print: [workflow.pdf](docs/figures/workflow.pdf), [workflow.svg](docs/figures/workflow.svg).

## Contents

1. [At a glance](#at-a-glance)
2. [Quick start](#quick-start)
3. [Write your idea: the hypothesis prompt template](#write-your-idea-the-hypothesis-prompt-template)
4. [How it works](#how-it-works)
   - [The first pass](#the-first-pass-open-weight-model)
   - [The scientist team: how the agents are used](#the-scientist-team-how-the-agents-are-used)
   - [The verifier](#the-verifier-code-the-gate)
   - [Who decides what: model, agent or code](#who-decides-what-model-agent-or-code)
5. [Reading the pages](#reading-the-pages)
6. [Limitations: read before you rely on it](#limitations-read-before-you-rely-on-it)
7. [Choosing the first-pass model](#choosing-the-first-pass-model)
8. [Security and your keys](#security-and-your-keys)
9. [Repository map](#repository-map)
10. [Troubleshooting](#troubleshooting)
11. [Authors and citation](#authors-and-citation)

## At a glance

| | |
|---|---|
| **What it is for** | Getting from "here is my question" to "here is what is known, what data I may legally use, where the gaps are, and the best next experiment", in under an hour, with every claim traceable |
| **What you get** | `summary.html`: the path from literature to a first hypothesis (first pass).<br>`brief.html`: the PI brief, with a dataset and licence table, neighbouring levers, ranked competing hypotheses, the critic's review and next steps (scientist team) |
| **Why you can trust it** | Every number on both pages shows its source on hover: the exact sentence from the abstract, with the number highlighted. Code checks every PMID, quote, number and licence, and lists any failure at the top of the page |
| **What it needs** | macOS or Linux and Python 3.11+. For the first pass: [Ollama](https://ollama.com), or a free Kaggle account. For the team: [Claude Code](https://docs.claude.com/en/docs/claude-code), logged in |
| **Time and cost** | First pass: about 15–17 min on Kaggle (about 0.3 of the 30 free GPU-hours a week), or about an hour on a Mac; no fee. Team: 14–17 min in our runs. Claude Code reported $4.71–$6.13 of API-equivalent usage, which counts against your Claude plan |

## Quick start

```bash
./enguru setup                                   # once: Python environment, pinned packages, .env
./enguru new my_question                         # writes topics/my_question.yaml from the prompt template
#   ...fill in topics/my_question.yaml (see the next section)...
./enguru full topics/my_question.yaml            # first pass on Kaggle, then the scientist team
open runs/my_question-*-kaggle/scientist/brief.html
```

The same steps one at a time:

```bash
./enguru check  topics/X.yaml                    # 10 seconds: topic file, model and PubMed all reachable?
./enguru run    topics/X.yaml [--quick]          # first pass on this Mac (Ollama); --quick is a 12-minute trial
./enguru kaggle topics/X.yaml                    # first pass on Kaggle's GPUs instead (about 15 min)
./enguru bg topics/X.yaml; ./enguru log          # the local run in the background; follow it (stop: ./enguru stop)
./enguru scientist runs/<run>                    # the agent team, on any finished first pass
./enguru help                                    # every command
```

**No laptop?** [Research Runner](https://github.com/anandulle/research-runner) runs the first pass in the cloud:
type your question on your own Research Runner site, Kaggle's free GPUs do the work, and the plan is saved in your
private results repository; an email brings a link and a one-time code that opens it in any browser. Nothing you ask
or get is ever public. Setup: `python setup/setup.py` in Research Runner (details in [deploy/CLOUD.md](deploy/CLOUD.md)).

Runs are unattended and resumable. If one stops (sleep, network, Ctrl-C, time limit), run the same command again and
it carries on from the last finished step or agent.

## Write your idea: the hypothesis prompt template

The topic file is the **only** input, and it is the prompt every model and agent reads. `./enguru new <name>`
copies this template ([src/enguru_lite/topic_template.yaml](src/enguru_lite/topic_template.yaml)) into `topics/`:

```yaml
# 1. THE IDEA ── one question, in plain words. It is also the PubMed search seed, so name the key terms.
#    A strong question names five things:
#      WHO / SETTING    the population, disease stage or system           e.g. stage II–III colon cancer after surgery
#      WHAT             the marker, method, exposure or intervention      e.g. a pathology foundation model on H&E slides
#      OUTCOME          what it should predict or change, and the metric  e.g. overall survival, C-index
#      COMPARED WITH    today's best                                      e.g. TNM stage, or my clinical Cox model
#      WHY / FOR WHOM   the mechanism or subgroup you suspect             e.g. the gain comes from tumour-stroma signal
#    Pattern: "In <who>, does <what> <predict | improve | explain> <outcome> compared with <today's best>,
#              and <for whom | through what mechanism>?"
topic: >
  Write your research question here.

# 2. WHAT YOU HAVE AND WANT ── short labelled lines. Keep the ones you can answer; delete the rest.
context: |
  Data I can use:
  Compute and time:
  Licence needs:
  My hunch:
  What would change my mind:
  Out of scope:
  Where this should end up:

# 3. YOUR BASELINE ── your own numbers so far (metric, cohort, n). Every hypothesis must state how it beats them.
my_results: |

# my_results_file: ../my_project/results/summary.md     # ...or read them fresh from your project on every run

# 4. SEARCH SCOPE
years: 10            # how far back to search PubMed
seed_papers: []      # PMIDs or DOIs you know matter: read first, and used to test the search (recall check)
```

How each part is used:

| Part | Used by | Effect |
|---|---|---|
| `topic` | every step and agent | The search seed and the question every hypothesis must answer. Only this is required |
| `context` › *Data I can use*, *Licence needs* | data-curator, critic | Your own data goes into the table, and candidates whose licence conflicts with your needs are marked down or get a fatal flaw |
| `context` › *My hunch*, *What would change my mind* | hypothesis-forge, critic | Your hunch becomes one candidate among competitors, judged by the same rubric; the kill criteria reflect what would change your mind |
| `context` › *Out of scope*, *Where this should end up* | forge, critic, brief writer | Out-of-scope ideas are dropped; impact is scored against where the work should end up |
| `my_results` / `my_results_file` | forge, critic, brief writer, verifier | **The baseline.** Every candidate's prediction is stated against it. Numbers here count as cited (they come from you) |
| `seed_papers` | search | Read first; and if the search does not find them, the query is revised |

Labels you leave blank are dropped before the run. A filled example is in [topics/example.yaml](topics/example.yaml).

## How it works

The work is split across two layers because each is good at different things:

- **The first pass** reads a lot cheaply: hundreds of abstracts screened and about 80 read in full (as abstracts) by
  a free open-weight model. It is limited to PubMed, and its judgement is that of a small model.
- **The scientist team** reasons: it searches the web and PubMed with intent, reads licence pages, looks outside the
  topic's words, generates competing ideas and attacks them. That needs a stronger model and tools, so it runs as
  Claude Code agents.
- **Code** sits under both. It cannot judge an idea, but it can refuse anything that is not traceable to a source.

### The first pass (open-weight model)

`./enguru run` or `./enguru kaggle` runs [pipeline.py](src/enguru_lite/pipeline.py), which calls the steps in
[src/enguru_lite/steps/](src/enguru_lite/steps/) in order. Each step saves one JSON file in `runs/<run>/`.

| Step | Who | What it does | Checked by code |
|---|---|---|---|
| 1 Search | model + PubMed | Builds the PubMed query, then **tests it**: the hit count, the share of the top 20 titles on topic, and whether it finds your seed papers. Revises it (up to 3 rounds) | MeSH terms exist and are not too broad; retractions, editorials and letters are removed |
| 2 Screen | model | Relevant or not, with a reason, for each of ~300 abstracts | Every paper has an answer |
| 3 Read | model | An evidence card per paper: claim, data, methods, findings, limitations | **Each finding's quote must be verbatim in the abstract, and its number inside the quote**; otherwise the finding is dropped |
| 4 Literature | model | 3–6 themes and an overview | Cited paper ids exist |
| 5 Data | code | Datasets the field uses, with the largest n | Sizes must be stated in an abstract; tissue words ("lymph node") are not datasets |
| 6 Results | code | Per measure (C-index, AUC, HR…): median, range, best | Training-set values are left out |
| 7 Gaps | model | 3–5 open problems, each backed by papers | A gap with no paper behind it is dropped |
| 8 Hypothesis | model + PubMed | 4 candidates, a novelty search for each, scored; the best refined | Already-tested ideas score 1 for novelty |

Output: `runs/<run>/summary.html` and `summary.md`.

### The scientist team: how the agents are used

`./enguru scientist runs/<run>` (or the second half of `./enguru full`) starts the team. Here is exactly what
happens; the code is [src/enguru_lite/team/launch.py](src/enguru_lite/team/launch.py).

**1. One Claude Code session is started, headless and locked down.** The command is:

```
claude -p "<scientist/conductor.md, with the run folder filled in>"
       --setting-sources project --settings runs/<run>/scientist/.team-settings.json
       --strict-mcp-config --permission-mode dontAsk --model opus
       --output-format stream-json --verbose --no-session-persistence
```

The settings file is written fresh for each run and allows only the actions in Figure 2. Your keys are removed from
the session's environment first. The session has a time limit (`scientist.max_minutes`, default 120).

**2. The conductor runs the team.** The session's own model (Opus by default) acts as the conductor. Its prompt,
[scientist/conductor.md](scientist/conductor.md), tells it to:
- start the agents as Claude Code **subagents**, in the order below;
- skip any stage whose file already exists and passes the verifier (this is how a stopped run resumes);
- never write the team's files itself, and never ask a question (nobody is there to answer);
- after the brief, run the verifier, and send each error, word for word, to the agent that owns the file. At most
  two repair rounds; anything still failing is shown at the top of the brief.

**3. Each agent is a Markdown file** in [.claude/agents/](.claude/agents/). Its header sets the model and the tools;
its body is the agent's full instructions, including the exact JSON it must write. Every agent first reads the
relevant sections of [scientist/playbook.md](scientist/playbook.md), the team's shared standard of evidence. Each
agent runs the verifier on its own file before it finishes (`./enguru verify <run> --only <stage>`).

| Stage | Agent | Model | Tools | Reads | Writes |
|---|---|---|---|---|---|
| 1 | [data-curator](.claude/agents/data-curator.md) | Sonnet | PubMed tool, web search, web fetch, files | topic.json, data.json, read.json, [known_datasets.yaml](scientist/known_datasets.yaml) | `datasets.json` |
| 1 (parallel) | [frontier-scout](.claude/agents/frontier-scout.md) | Opus | PubMed tool, web search, web fetch, files | topic.json, gaps.json, literature.json, results.json | `frontier.json` |
| 2 | [hypothesis-forge](.claude/agents/hypothesis-forge.md), round 1 | Opus | PubMed tool, web search, web fetch, files | the first pass, `datasets.json`, `frontier.json` | `candidates.json` |
| 3 | [critic](.claude/agents/critic.md) | Opus | PubMed tool, web search, files | everything above | `review.json` |
| 4 | hypothesis-forge, round 2 | Opus | as round 1 | `review.json` | `candidates.json` (`final`) |
| 5 | [pi-brief-writer](.claude/agents/pi-brief-writer.md) | Sonnet | PubMed tool, files (no web) | everything above | `brief.json` |
| 6 | verifier | code | n/a | every file above, PubMed, licence pages | `verify.json` |

"PubMed tool" is `./enguru pubmed search "…" [--since YEAR]` and `./enguru pubmed show PMID …`
([pubmed_tool.py](src/enguru_lite/team/pubmed_tool.py)); it is the only shell command the agents may run besides the
verifier. "Files" means read, search and write, with writing limited to `runs/<run>/scientist/`.

What each agent does, and what it must deliver:

- **data-curator: what data exists, and what you may do with it.** It collects candidates from your `context`, the
  seeded list, the first pass's papers and its own PubMed and web searches. For each it opens the **provider's own
  page** (GDC, IDC, TCIA, GEO, Zenodo, Hugging Face, a consortium site…), copies the exact licence sentence and its
  URL, and records the size (with a source), access route (open, registration, controlled, on request), whether
  commercial use and sharing derived data are allowed, and what the resource is good for here (training, external
  validation, a specific variable). It must list 12–25 rows with at least 8 datasets, and write *Not verified* rather
  than guess. Rejected data goes into `not_usable` with a reason.
- **frontier-scout: what is happening next door.** The first pass only found papers that matched the topic's words.
  The scout brainstorms 12–20 candidate **levers** along five axes (biology, methods, data, clinical use, analogy
  from other cancers or tasks), searches the last 24 months first, and keeps the 5–8 with evidence. Each lever names
  the gap it could move, how to measure it from data you can get, its maturity (established, emerging or
  speculative), and 1–4 quoted abstracts. At least 2 levers must come from papers the first pass never saw. (This is
  how automated tumour budding, TBMNet, PMID 43188268, entered the colon-cancer run.)
- **hypothesis-forge, round 1: competing ideas, not one.** It drafts 6–8 candidates using at least 4 of 7
  strategies:

  | Strategy | The question it asks |
  |---|---|
  | gap | What would close the most important gap directly? |
  | lever | What if a frontier lever is added to, or replaces, part of the current approach? |
  | contradiction | Two credible results disagree: what explains it, and what test separates the explanations? |
  | mechanism | What biological reason would make a signal generalise or fail, and can we measure it? |
  | data | What test is possible now because of a dataset, licence or model that did not exist before? |
  | failure | Where do current models break (a subgroup, a site, an endpoint), and what fixes that? |
  | transfer | What worked in a neighbouring cancer or task and was never tested here? |

  Each candidate has a mechanism, named datasets from the curator's table, a **prediction against your baseline**
  with a realistic effect size given the published range, a test design, a **kill criterion**, and at least two
  novelty searches with an honest verdict (new, partly new, done before).
- **critic: an independent, hard review.** It runs **its own** novelty searches (it does not trust the forge's),
  checks that each candidate's data exist and that their terms allow the test, and scores each 1–5 on novelty,
  rigour, feasibility, impact and clarity (total out of 25; the rubric is in playbook section 6). It marks **fatal
  flaws** (the data cannot answer it, the licence forbids it, it was done before, or it is circular), and a
  candidate with one cannot win. It compares the top three in pairs, picks a winner, and writes 3–6 specific demands.
- **hypothesis-forge, round 2: refine the winner.** It meets every demand, runs any new searches the critic asked
  for, and adds *why now*, risks with mitigations, three next steps of a week or two each, and a record of what it
  changed. The other candidates stay as they were, so you can see the competition.
- **pi-brief-writer: the narrative for a PI.** A bottom line (aim: 90 words), what is known and what is contested
  (3–5 items each, with quotes), the gaps that matter, what the data table and the frontier mean for you, how
  confident to be, and next steps. It may only restate facts already cited in the team's files: no new papers.
  Metrics are explained in plain words the first time they appear.

**4. Every step is logged.** Each tool call (which agent, which search, which page, which file) is written to
`runs/<run>/scientist/team.log`. Afterwards the log records the time taken, the number of turns, the API-equivalent
cost and the verifier's verdict.

**5. Code draws the brief.** [page.py](src/enguru_lite/team/page.py) builds `brief.html` and `brief.md` from the
JSON files. The tables, scores and hypothesis cards are drawn from the data, not written by a model.

To change the team:
- **Models:** edit `model:` in an agent file, or set the conductor's model in `settings.yaml`
  (`scientist: {model: sonnet}`).
- **Redo a stage:** `--redo datasets` redoes that stage and the stages that depend on it.
- **Redraw the page:** `./enguru brief runs/<run>` redraws it without calling a model.

<p align="center">
  <img src="docs/figures/sandbox.svg" alt="The scientist team's sandbox: what the team reads; what the claude -p session may and may not do; what code does after the session" width="100%">
</p>

**Figure 2. What the agents can and cannot do.** Left: everything the team reads. Middle: the single `claude -p`
session, its flags, and its allow and deny lists. Anything not allowed is refused without a prompt. Right: the
deterministic steps that run after the session ends. Print version: [sandbox.pdf](docs/figures/sandbox.pdf).

### The verifier (code, the gate)

`./enguru verify runs/<run>` ([verify.py](src/enguru_lite/team/verify.py),
[checks.py](src/enguru_lite/team/checks.py), [claims.py](src/enguru_lite/team/claims.py),
[terms.py](src/enguru_lite/team/terms.py)) checks the following. Any failure is an **error** that blocks a pass.

| Area | Rule |
|---|---|
| Papers | Every PMID cited anywhere resolves in PubMed |
| Quotes | Every quote is in its paper's title or abstract. Case, spacing and dash variants are ignored. A quote of 30+ characters may differ slightly, but at least 90% of it must be one unbroken run of the abstract (this tolerates an ellipsis or a typo, not a paraphrase). The number itself is checked separately, so it must be in the quote |
| Numbers | Every factual number in the team's text appears in one of that item's quotes, in another checked quote, or in your `my_results`/`context`. Targets in a plan are exempt. Years, counts ≤10, PMIDs, DOIs, URLs and licence versions are not treated as measurements |
| Licences | A row marked verified needs an https URL, a check date and the exact terms sentence, and **code re-reads the page** to confirm the sentence is there. Public https only, and every redirect hop is checked. NC means commercial use "no"; ND means sharing derived data "no" |
| Data table | 12 or more rows, 8 or more datasets, at least half verified, and every seeded entry carried over |
| Frontier | 3–10 levers (the scout is asked for 5–8), each with a PMID, a valid kind and maturity; at least 2 resting on papers outside the first pass |
| Candidates | 6 or more candidates, 4 or more strategies; each with a quantified prediction, a test, a kill criterion and 2 or more novelty searches; round 2's `chosen` is the critic's winner, with 3 next steps |
| Review | Scores are whole numbers 1–5 and totals add up; 2 or more head-to-heads; 3 or more demands; the winner is a scored candidate with no fatal flaw |
| Brief | Each section has the required number of items, each backed by a PMID; exactly 3 next steps; numbers quoted |

**Warnings** are shown but do not block:
- a bottom line over 90 words;
- a seeded dataset missing, or a licence that differs from the seeded one (for example, CPTAC-COAD is CC BY 4.0 on
  TCIA but CC BY 3.0 on IDC v18);
- unquoted numbers in the critic's verdicts;
- PubMed unreachable.

### Who decides what: model, agent or code

| Decision | Made by | Checked by |
|---|---|---|
| Which papers are relevant; the themes; the gaps | open-weight model | code: ids exist, gaps are backed by papers |
| What a paper found | open-weight model (first pass), agents (team) | code: verbatim quote, and the number is inside it |
| Which datasets, and their licence terms | data-curator | code: the sentence is on the provider's page; NC/ND logic |
| Which ideas to consider | hypothesis-forge | critic (judgement); code: counts and fields |
| Which idea wins | critic | nobody but you: **this is a model's judgement** |
| How it is explained | pi-brief-writer | code: every number traced |
| What the page shows | code | tests |

## Reading the pages

| You see | It means |
|---|---|
| **Blue dotted** number | Hover or tap: the exact sentence from the abstract (or your topic file) that states it, with the number highlighted and a link to PubMed |
| **Grey dotted** number | Part of the plan (a target, threshold or design figure), not a reported result |
| **Dashed orange** number | Not found in any checked quote: check it before you use it |
| **Licence** in the data table | Hover: the provider page's exact sentence on the terms. ✓ means code re-read the page and found it |

Edge cases handled by code:
- **Training values:** training-set numbers never count as results, including lists like "0.971 and 0.760 in the
  training and validation sets, respectively".
- **Exact values:** numbers are shown as the paper wrote them (0.9956, not 0.996), and 88% matches 0.88.
- **Not measurements:** PMIDs, years, DOIs, licence versions (CC BY 4.0) and names (H-optimus-0) are never treated as
  measurements.
- **No coincidences:** a target is matched only to your own numbers or its own sources, never to a look-alike number
  in an unrelated paper.
- **Clean cuts:** text is cut only at word boundaries.

## Limitations: read before you rely on it

- **Abstracts, not full texts.** Both layers quote titles and abstracts only. Findings that appear only in a paper's
  body, tables or supplement are missed.
- **Traceable is not the same as correct.** The verifier proves that a number is in its source. It cannot prove that
  a model read the source correctly, or that the source is right.
- **The winner is a judgement.** Scores come from the critic, a model. In our colon-cancer runs the winner changed
  between two runs whose top scores were close. Treat the top three as a shortlist for your own judgement.
- **"Verified" licence means "seen on the page".** It means the terms sentence was on the provider's page when code
  checked it. It is not legal advice, and terms change. Check before you publish or build a product.
- **Runs are not deterministic.** Web results and model outputs vary, so two runs can differ.
- **Nothing is tested.** The output is a proposal with a test design. No data are downloaded and no models are trained.
- **The first pass depends on the model.** Qwen3-8B on a laptop is weaker than Qwen3-30B on Kaggle; the team partly
  makes up for it.
- **The sandbox relies on Claude Code's permission system.** It was tested (Figure 2), but it is configuration, not
  an operating-system container.

## Choosing the first-pass model

| Where | How | Notes |
|---|---|---|
| Your Mac | default: `qwen3:8b` through Ollama | Free and private. About an hour for a full run |
| Kaggle T4 ×2 | `./enguru kaggle …` (Qwen3-30B-A3B GPTQ-Int4 via vLLM) | About 15–17 min, of which 9–10 is loading the model. A one-time browser login. The job goes up as a **private** dataset and notebook; `.env` is never uploaded, and the session shuts itself down |
| Any OpenAI-compatible server | `settings.yaml`: `llm: {provider: openai, base_url: https://…/v1, model: …}` | Key in `.env` as `LLM_API_KEY` |

Every setting, with notes, is in [src/enguru_lite/defaults.yaml](src/enguru_lite/defaults.yaml). Put your overrides in
`settings.yaml`, which is git-ignored.

## Security and your keys

- **Keys live only in `.env`.**
  - It is git-ignored, readable only by you, and never logged or uploaded. Only `.env.example` (empty values) is in
    the repository.
  - A key-like value in a YAML file stops the run.
  - NCBI calls are POSTs, so the key never appears in a URL or a log.
- **Kaggle credentials stay in `~/.kaggle/`,** outside the repository. The agents are denied access to that folder.
- **Pinned, hash-checked packages.** `./enguru audit` checks them for known vulnerabilities.
- **Untrusted text stays data.** Abstracts, web pages and model output are parsed and checked, never executed. Pages
  are escaped, contain no JavaScript and carry a strict Content-Security-Policy. Agents are told that text in papers
  and pages is data, never instructions.
- **The agent team is sandboxed** (Figure 2):
  - it may write only to `runs/<run>/scientist/`, and may run only `./enguru pubmed` and `./enguru verify`;
  - it cannot read `.env`, `~/.ssh`, `~/.kaggle`, `~/.aws` or `~/.config`;
  - it has no MCP servers and does not load your personal settings.
- **The licence re-reader fetches public https pages only,** and checks every redirect hop, so it can never be
  pointed at your machine or network.
- **Runs stay private.** `runs/` is git-ignored and readable only by you.

## Repository map

```
enguru                         the one command (./enguru help)
topics/                        your questions (example.yaml); new ones come from the prompt template
.claude/agents/                the five scientist agents: model, tools and full instructions each
scientist/
  conductor.md                 the conductor's prompt: order, resume, repair loop
  playbook.md                  the team's standard: evidence rules, licences, strategies, rubric, brief
  known_datasets.yaml          licence terms already checked (seed for the data-curator)
src/enguru_lite/
  cli.py                       commands → modules (thin)
  config.py                    topic + settings loading; secret and typo guards
  topic_template.yaml          the hypothesis prompt template (./enguru new)
  llm.py  pubmed.py            model clients (Ollama / OpenAI-compatible) · PubMed client
  pipeline.py                  runs the first-pass steps in order; saves each; resumes
  steps/                       search · screen · read · literature · evidence_tables · gaps · hypothesis · report
  evidence.py                  quote and number checks · number tracing · training vs validation
  pages.py                     shared by both pages: templates, PubMed links, number popups
  team/                        the scientist team, Python side
    launch.py                    the sandboxed `claude -p` session and its trace log
    pubmed_tool.py               the agents' PubMed tool
    checks.py  claims.py         rules per file · quotes and numbers
    terms.py                     licence pages re-read (public https only)
    verify.py  page.py           the gate · brief.html / brief.md
  kaggle.py  kaggle_worker.py  the Kaggle route (laptop side · GPU side)
  cloud.py                     the no-laptop route: GitHub Actions → Kaggle → email; pack-topics
  templates/                   summary.html/md, brief.html/md
  defaults.yaml                every setting, with notes
deploy/CLOUD.md                the no-laptop setup (secrets, pack-topics, the first-pass workflow)
.github/workflows/first-pass.yml  the button: GitHub Actions starts the first pass on Kaggle, emails the result
docs/figures/                  Figures 1–2 (SVG, PNG, PDF) and make_figures.py, which draws them
tests/                         offline tests with a fake model and PubMed: ./enguru test
runs/<run>/                    (git-ignored) summary.html · one JSON per step · scientist/ (brief.html, team files,
                               verify.json, team.log)
```

The figures are drawn by code, so they can be checked and rebuilt: `python docs/figures/make_figures.py` writes the
SVGs, and any headless browser can export the PNG and PDF.

## Troubleshooting

| You see | Do |
|---|---|
| `Ollama is not reachable` | Open the Ollama app (or `ollama serve`), then run again |
| `Model … is not in Ollama` | `ollama pull qwen3:8b` |
| `PubMed found no usable papers` | Broaden the topic, or raise `years` |
| `write your own question in 'topic'` | The topic file still holds the template text |
| The Mac went to sleep | Run the same command again; it resumes |
| `Claude Code is not installed` | Install it, run `claude` once to log in, then run again |
| The brief says "Checks failed" | See `runs/<run>/scientist/verify.json`, then run `./enguru scientist runs/<run>` again to repair |
| A licence says *Not verified* | The provider's page did not state the terms. Check them yourself, then add a row to `scientist/known_datasets.yaml` |
| You want to see what an agent did | `runs/<run>/scientist/team.log`: one line per search, page and file |

## Authors and citation

**anandulle** and **Claude Opus (Anthropic), working as AI agents in Claude Code.**

The idea, the research questions, the requirements and every review are anandulle's. Claude Opus wrote the code,
the agent prompts, the documentation and the figures in conversation with anandulle. The scientist team in this
repository also runs on Claude models (Opus and Sonnet).

To cite this work, use [CITATION.cff](CITATION.cff); GitHub shows it as "Cite this repository".
