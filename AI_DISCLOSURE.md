# AI Usage Appendix

**Student:** Bach Nguyen (bxnwx2) **Course:** DATA SCI 8420 **Project:** Leak-free EEG emotion recognition on Nautilus

This appendix follows the course's Generative AI Usage Policy: tools, purpose, prompts and responses, and process.
Items marked **[STUDENT: …]** are facts only the student can confirm; they must be completed before submission.

## 1. Tools used

| Tool | Version | When |
|---|---|---|
| Claude Code (Anthropic), VS Code extension | Model: Claude Opus 5.5 (`claude-opus-5-5`) | One session, 2026-12-17 to 2026-12-18 |
| [STUDENT: any other AI tools used, e.g. Grammarly, Copilot, ChatGPT, or "None"] | | |

## 2. Work that existed before the AI session

These parts come from my earlier coursework and were brought into this project:

- **Research question and motivation.** From the CMP_SC 4001/4720 group project *Brainwaves and Emotions* (Green, Nguyen, Leung, 2025), which reported 69% on SEED-IV with a subject-mixed split, and from my **Lab 5.04** review of a Kaggle notebook. In that review I identified that random splits of overlapping windows and a scaler fit before splitting inflate accuracy, which is the central question this project tests.
- **Dataset identification.** GAMEEMO was my "Dataset 2" in Lab 5.04, where I proposed leave-one-subject-out evaluation on it.
- **Repository skeleton** (commit `071dc21`, "SEED-IV evaluation skeleton": original `main.py`, `README.md`, `k8s/loso-job.yaml`), plus the **Dockerfile** and **`.gitlab-ci.yml`** from Labs 6.01/6.02. [STUDENT: state whether AI tools were used to write these, and which.]

## 3. What the AI produced in this session

The AI wrote the following directly into the repository. I ran and tested the code but did not write it.

**Code**
- `main.py`: the GAMEEMO loader (band-pass filtering, differential-entropy features, `.npz` caching), the `random_window` and `within_block` protocols, the synthetic-data generator, and the loader robustness fixes (dot-folders, renamed copies, `.mat` fallback, delimiter sniffing, skipping unusable recordings). The SEED-IV parts are from the earlier skeleton.
- `scripts/run_index.sh`, `scripts/make_figures.py`, `scripts/nautilus_all.sh`, `scripts/jupyter_fallback.sh`.
- `k8s/gameemo-job.yaml`, `k8s/prep-job.yaml`, `k8s/smoke-test-pod.yaml`, `k8s/pvc-shell-pod.yaml`. The old `k8s/loso-job.yaml` was removed.
- `.gitignore`, `.dockerignore`, `.gitattributes`, and the `matplotlib` entry in `requirements.txt`.

**Documentation:** `README.md` (rewritten), `SETUP.md`, `CLOUDSETUP.md`, `evidence/README.md`, and this file's structure.

**Report**
- The complete first draft of `report/main.tex`: every section from the abstract to the conclusion, including the written interpretation of the results (for example, explaining the below-chance pooled result as reliance on subject/recording identity, and the arousal-versus-valence reading of the confusion matrices), plus the choice of references in `report/refs.bib`.
- The figures and tables are produced by `scripts/make_figures.py` (AI-written) from the results of my Nautilus runs.
- I then revised the draft by rewording it sentence by sentence. The structure, arguments, interpretations and numbers of the submitted report come from the AI draft. [STUDENT: add any parts you changed in substance.]

**Planning and troubleshooting:** a time plan; the suggestion to switch from SEED-IV to GAMEEMO when SEED-IV access was unavailable; the experiment matrix; and diagnosis of GitLab token scope/role errors, an SSH host-key warning, a Kaggle client packaging bug, a malformed dataset copy (subject S26), and the cluster-wide `etcdserver: database space exceeded` outage.

## 4. What I did

- Supplied the course requirements, the project guidelines, the AI policy, and my earlier lab reports.
- Made the decisions: the dataset (GAMEEMO, after SEED-IV was unavailable), the report format (LaTeX), and the code repository (Nautilus GitLab).
- Ran every step on Nautilus myself:
  - Ran all commands in my JupyterHub terminal.
  - Created and managed the GitLab and Kaggle credentials.
  - Pushed to GitLab (which ran the CI image builds).
  - Ran the prep Job and the 27-pod experiment Job.
  - Took the screenshots in `evidence/screenshots/`.
- Pasted command output back to the AI so it could diagnose errors.
- Reviewed the results.

I carried out the deployment and execution of the pipeline on Nautilus myself, which is the course's core learning objective: the CI build, the registry image, the Secret, the PVC, the prep Job and the 27-pod Indexed Job. The AI wrote the scripts and manifests and diagnosed the errors I reported.

## 5. Prompts and complete AI responses

The policy requires the exact prompts and the complete, unedited responses. They are in the full session transcript, [`ai_transcript/claude_code_session.md`](ai_transcript/claude_code_session.md).

- **Redactions:** only credentials and personal contact details are removed (GitLab access tokens, the Kaggle API token, an SSH key passphrase, and an e-mail address), each marked `[REDACTED-…]`.
- Every prompt and every visible AI reply is complete, including the code and files the AI wrote and the later discussion of this course's AI policy.
- Long tool outputs (command logs, file reads) are shortened with a visible marker, and attached images and PDFs appear as placeholders. The model's internal reasoning is not part of the visible replies and is not included.
- The original, unredacted session log is available on request.

## 6. Verification

- Every reported number comes from `reports/fold_results/`, written by the Kubernetes Job `job-bxnwx2-gameemo` (27 pods, 2026-12-18), and the logs and screenshots are in `evidence/`.
- The AI re-checked the figures quoted in the report draft against those fold files.
- [STUDENT: confirm whether you independently checked the references and the report's claims.]
- [STUDENT: confirm that you can explain the submitted code, after reviewing it.]