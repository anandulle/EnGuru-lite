# The first pass in the cloud: no laptop needed, nothing public

The easy way is **[Research Runner](https://github.com/anandulle/research-runner)**: `python setup/setup.py` sets up
everything below in your own GitHub account. This page explains how it works and how to do it by hand.

```
you (your Research Runner site): type a question, tap "Make my research plan"
  → your PRIVATE results repository: research-planner reads the question from the run's event file (never logged)
    and runs this repository's code: `python -m enguru_lite cloud <name>`
  → Kaggle GPU T4 ×2: vLLM + Qwen3-30B-A3B, the eight first-pass steps (about 20–30 min)
  → the plan is saved in the results repository (enguru/<run>/: summary.html, summary.md, run.zip, meta.json)
  → its publisher locks the plan (and run.zip) with a one-time code, puts the locked copy on your site and emails
    you a link and the code; your site shows only that the plan is ready
```

The Claude agent team is not run in the cloud (it needs your Claude login). Continue a plan on your laptop: open it
with its code, take **Data (.zip)**, unzip it into `runs/`, then `./enguru scientist runs/<folder>`.

## Privacy

- The question exists only in the private results repository and in the Kaggle session (a private dataset and
  notebook). It is never in a step's settings, so it is not in any log.
- The plan is never public: your site holds only a locked copy that the code in your email opens, and a status list
  (kind, time, done/failed) without titles, questions, labels or numbers.
- `cloud` prints only Kaggle's state and timings, never a topic's name, question, search or result.

## This repository's own workflow (optional)

`.github/workflows/first-pass.yml` runs a topic you keep in the `ENGURU_TOPICS` secret by its name (read from the
event file, never printed). It needs, in this repository: `KAGGLE_USERNAME`, `KAGGLE_KEY`, `ENGURU_TOPICS`
(`./enguru pack-topics topics/*.yaml | gh secret set ENGURU_TOPICS`), `RESULTS_DEPLOY_KEY` (the private half of a
deploy key with write access on your results repository; optional variable `RESULTS_REPO` = owner/name), and for the
email fallback `ENGURU_EMAIL_FROM`, `ENGURU_EMAIL_TO`, `SMTP_PASSWORD`. `setup.py --with-first-pass` sets them.

## Settings

| Setting | Where | Effect |
|---|---|---|
| `kaggle.cache_kernels` | `defaults.yaml` | Kaggle notebooks holding the saved model and vLLM wheels (Scribe's build-cache); attached when finished, else downloaded |
| `ENGURU_KAGGLE_KERNEL`, `ENGURU_KAGGLE_DATASET` | environment | a separate Kaggle notebook and dataset (the planner uses its own, so runs never share one) |
| `RESULTS_REPO` / `RESULTS_REPO_URL` | environment | where results are saved (default `<owner>/research-results`) |

A run waits up to 60 minutes for an earlier run on the same Kaggle notebook and is capped at 170 minutes on Kaggle.

## If something goes wrong

| You see | Do |
|---|---|
| "Kaggle rejected the login" | Make a new Kaggle token and save it as `KAGGLE_KEY` |
| A failed plan in your site's Log | The reason is shown; starting it again is safe |
| "missing GitHub secret(s): …" | Add the named secrets (the run stops before using any GPU time) |
| No email | Check the publish workflow in the results repository; `SMTP_PASSWORD` must be a Gmail app password for the sender |
