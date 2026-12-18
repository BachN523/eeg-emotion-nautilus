# Generative AI Disclosure

**Student:** Bach Nguyen (bxnwx2) **Course:** DATA SCI 8420 **Project:** Leak-free EEG emotion recognition on Nautilus

> If the course provides an official AI-disclosure form, fill it in with the information below and add it to this folder; this file is the record of what was used and how.

## Tools used

| Tool | Version / model | Where |
|---|---|---|
| Claude Code (Anthropic) | Claude Opus 5.5, VS Code extension | Code, configuration, documentation, report drafting |

## What the AI did

- **Code:** helped write and refactor `main.py` (GAMEEMO loader, differential-entropy features, the `random_window` and `within_block` protocols, synthetic-data generator), `scripts/run_index.sh` and `scripts/make_figures.py`, and caught a bug where the loader skipped GAMEEMO's `.csv format/` folder.
- **Cloud configuration:** drafted the Kubernetes manifests in `k8s/` (Indexed Job, smoke-test pod, PVC helper pod) and the `.gitignore` / `.dockerignore` rules that keep licensed data and credentials out of the repository and image.
- **Documentation:** drafted `README.md`, `SETUP.md` and `CLOUDSETUP.md`.
- **Report:** drafted the LaTeX structure and text in `report/`, which I edited.
- **Troubleshooting:** GitLab authentication (token scopes and roles) and SSH host-key warnings.

## What I did

- Chose the research question (does EEG emotion recognition survive leak-free evaluation?) building on my CMP_SC 4001/4720 group project and my Lab 5.04 review of a Kaggle notebook that reported 98% with a random-window split.
- Selected and downloaded the dataset, ran every experiment on Nautilus (CI pipeline, image, PVC, Job), and collected the logs and screenshots in `evidence/`.
- Checked the generated code by running it (synthetic smoke test, then real data), reviewed the results, and checked and edited the report's claims and references.

## Verification

All reported numbers come from `reports/fold_results/` produced by the Kubernetes Job, not from the AI. References were checked against the original publications.
