# The first pass in the cloud: no laptop needed

Click a button on GitHub (or run one `gh` command from any device). GitHub Actions starts the first pass on
Kaggle's free GPUs (T4 ×2, Qwen3-30B-A3B through vLLM). The result is saved to your **private** repository
`research-results` and shown in [Research Runner](https://anandulle.github.io/research-runner/) → Results (the
summary page, and the run folder to continue on a laptop); a short email says it is ready. It is free: no paid AI API.

```
you: Run workflow "first-pass", topic = colon_survival
  → GitHub Actions: reads that topic from the ENGURU_TOPICS secret, uploads it to a PRIVATE Kaggle dataset
  → Kaggle GPU T4 ×2: vLLM + Qwen3-30B-A3B, the eight first-pass steps (about 15–25 min)
  → GitHub Actions: saves it to the private repo research-results, emails you a short notice
  → Research Runner → Results: read the plan on any device
```

The Claude agent team is not run in the cloud (it needs your Claude login and costs about $5–6 a run). Continue
any emailed run on your laptop: unzip the run folder into `runs/`, then `./enguru scientist runs/<folder>`.

## Your questions stay private

The repository and its Actions logs are public, so:
- the topics travel only in the **`ENGURU_TOPICS` secret**, never in the repository or the workflow's inputs;
- the log shows the topic's **name** you chose, Kaggle's state and timings, never the question, the searches or a
  result. A test checks this;
- the summary, the run folder and any error go only to your email.

Pick topic names that do not give your idea away (`colon_survival` is fine).

## One-time setup

1. **Secrets:** GitHub → this repository → Settings → Secrets and variables → Actions → New repository secret.

   | Secret | Value |
   |---|---|
   | `KAGGLE_USERNAME` | your Kaggle user name |
   | `KAGGLE_KEY` | Kaggle → Settings → API → Generate New Token (a `KGAT_…` token or a legacy key) |
   | `ENGURU_EMAIL_FROM` | the Gmail address that sends the result |
   | `ENGURU_EMAIL_TO` | where it goes (several: separate with commas) |
   | `SMTP_PASSWORD` | a Gmail app password for `ENGURU_EMAIL_FROM` (myaccount.google.com/apppasswords) |
   | `ENGURU_TOPICS` | your topic files, packed (next step) |
| `RESULTS_DEPLOY_KEY` | private key of a deploy key with write access to your private `research-results` repo (without it, the full result is emailed instead) |

2. **Pack your topics** into the `ENGURU_TOPICS` secret. Each file is checked exactly as a run would check it, and
   a `my_results_file` is read now and inlined:

   ```bash
   ./enguru pack-topics topics/colon_survival.yaml topics/other.yaml | gh secret set ENGURU_TOPICS
   ```

   (Without `./enguru setup`: `PYTHONPATH=src python -m enguru_lite pack-topics topics/*.yaml | gh secret set ENGURU_TOPICS`.)
   Run it again whenever you add or change a topic: the secret is replaced as a whole.

3. **Optional, faster runs:** if you also use Scribe, its `build-cache` workflow saves the same model and vLLM on
   Kaggle. EnGuru-lite attaches them by itself (`kaggle.cache_kernels` in `defaults.yaml`) and skips the ~17 GB
   download; without them it downloads as before.

## Run it

**From your phone or any browser:** [Research Runner](https://anandulle.github.io/research-runner/) → type the
topic name → *Run first pass*. It also lists recent runs. (Connect it once per device with a fine-grained GitHub
token: only these repositories, permission *Actions: Read and write*.)

Or GitHub → Actions → **first-pass** → Run workflow → type the topic name → Run. Or from any terminal:

```bash
gh workflow run first-pass.yml --repo <you>/EnGuru-lite -f topic=colon_survival
gh workflow run first-pass.yml --repo <you>/EnGuru-lite -f topic=colon_survival -f quick=true   # a short trial
```

One run at a time (they share one Kaggle notebook); a second click waits for the first. A run uses about 0.3–0.5
of Kaggle's 30 free GPU-hours a week and is capped at 170 minutes on Kaggle.

## If something goes wrong

| You see | Do |
|---|---|
| "Kaggle rejected the login" | Make a new Kaggle token and save it as `KAGGLE_KEY` |
| "missing GitHub secret(s): …" | Add the named secrets (the run stops before using any GPU time) |
| "no topic 'x' in ENGURU_TOPICS; it has: …" | Use one of the listed names, or pack the topic again |
| An email "first pass did not finish" | It holds the error and the end of the model server's log; run again (it is safe) |
| No email, and the email step failed | Gmail refused the app password: make a new one for `ENGURU_EMAIL_FROM` |
| "The Kaggle notebook is busy" | A run is still going on Kaggle; wait for it, or stop it on kaggle.com |
