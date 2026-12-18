# Leak-Free EEG Emotion Recognition on Nautilus

Four-class emotion recognition (boring, calm, horror, funny) from 14-channel consumer EEG ([GAMEEMO](https://doi.org/10.1016/j.bspc.2020.101951), 27 usable subjects). The project asks one question: **does the model still work on people it was never trained on?** To answer it, the same features and models are evaluated under four train/test splits, from the common but leaky random-window split to leave-one-subject-out. Every fold runs as a pod in a Kubernetes Indexed Job on the National Research Platform (Nautilus).

DATA SCI 8420 final project, Bach Nguyen (bxnwx2).

| Guide | What it covers |
|---|---|
| [SETUP.md](SETUP.md) | Step-by-step local run: install, synthetic smoke test, download, features, experiments, figures, report |
| [CLOUDSETUP.md](CLOUDSETUP.md) | Nautilus run: GitLab CI image, PVC, Indexed Job, collecting results and evidence |
| [AI_DISCLOSURE.md](AI_DISCLOSURE.md) | Generative-AI use |

## Repository layout

```text
main.py                  features (GAMEEMO DE / SEED-IV), protocols, models, one fold per call, --aggregate
scripts/run_index.sh     every experiment owned by Job pod i
scripts/make_figures.py  report figures + LaTeX results table from the fold JSONs
Dockerfile, .gitlab-ci.yml   image built by Kaniko in GitLab CI -> Nautilus container registry
k8s/gameemo-job.yaml     27-pod Indexed Job (one subject per pod)
k8s/smoke-test-pod.yaml  checks the image on synthetic data
k8s/pvc-shell-pod.yaml   helper pod for copying data/results to and from the PVC
reports/                 results: summary tables, figures, per-fold JSON (metrics only)
evidence/                screenshots and logs from the Nautilus run
report/                  LaTeX source of the final report (main.tex, refs.bib, figures/)
```

## Quick start

```bash
pip install -r requirements.txt
python main.py --synthetic /tmp/synth --extract /tmp/synth.npz                       # no download needed
python main.py --features /tmp/synth.npz --protocol loso --fold 0 --model svm
python main.py --dataset gameemo --data-dir gameemo --extract data/gameemo_de.npz    # real data (see SETUP.md)
python main.py --features data/gameemo_de.npz --protocol loso --fold 0 --model svm
python main.py --aggregate --results-dir results
```

## Evaluation protocols

| `--protocol` | Train on | Test on | Folds |
|---|---|---|---|
| `random_window` | 80% of shuffled windows | the other 20% (overlapping neighbors in train: **leaky**) | 5 |
| `pooled` | 80% of recordings, all subjects mixed | remaining recordings | 1 |
| `within_block` | first 70% of each of one subject's recordings | last 30% (no shared samples) | 27 |
| `loso` | 26 subjects | the held-out subject | 27 |

Features: each channel band-pass filtered into δ, θ, α, β, γ; differential entropy on 4 s windows every 2 s, giving 70 features. Models: logistic regression, RBF SVM, PCA + MLP (100, 50). Scalers are fit on the training fold only. `--subject-norm` z-scores each subject with its own unlabeled statistics and is reported as a separate, transductive setting.

## Data

GAMEEMO (Alakus, Gonen & Turkoglu, 2020) is on Kaggle under a "copyright-authors" license. It is **not** in this repository or in the container image; `.gitignore` and `.dockerignore` block raw data and feature files. Download instructions are in [SETUP.md](SETUP.md#3-download-gameemo).

The SEED-IV loader from the original proposal (EEG + eye-movement fusion, `within` and `loso_clip` protocols) is kept for future work; SEED-IV access had not been approved in time.

## Background and attribution

This project extends the CMP_SC 4001/4720 group project *Brainwaves and Emotions: Mapping the Mind with Machine Learning* (Joshua Green, Bach Nguyen, Bond Leung, University of Missouri, 2025; [repository](https://github.com/JoshGreen000/4001_CI_Bio_Eng_Final_Project)), which reported 69% on SEED-IV with a split in which every subject appeared in both training and test data. The code here is new; `--model mlp` re-implements that project's best configuration (PCA 99.9% variance + MLP) for comparison. No code was copied from the original repository. Generative-AI assistance is described in [AI_DISCLOSURE.md](AI_DISCLOSURE.md).
