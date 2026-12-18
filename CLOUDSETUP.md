# CLOUDSETUP: running on Nautilus (NRP)

How the reported results were produced on the National Research Platform (Nautilus) Kubernetes cluster. For a plain local run see [SETUP.md](SETUP.md).

| Item | Value |
|---|---|
| Namespace | `gp-engine-mizzou-dsa-cloud` |
| Code + CI | https://gitlab.nrp-nautilus.io/bxnwx2/eeg-emotion-nautilus |
| Image | `gitlab-registry.nrp-nautilus.io/bxnwx2/eeg-emotion-nautilus:latest` (also tagged with the commit SHA) |
| Storage | PVC `bxnwx2-pv`, mounted at `/data` in every pod |
| Workload | Indexed Job `job-bxnwx2-gameemo`: 27 pods × 1 CPU / 2 GiB |

```
 JupyterHub (GP-Engine)                     Nautilus GitLab                    Nautilus cluster
 ───────────────────────                    ───────────────                    ────────────────
 git push ───────────────────────────────▶  CI: Kaniko builds Dockerfile ──▶  registry image
 kaggle download GAMEEMO                                                             │
 main.py --extract  → gameemo_de.npz                                                 ▼
 kubectl cp ─────────────────────────────────────────────────────────▶  PVC /data/gameemo_de.npz
 kubectl create -f k8s/gameemo-job.yaml ─────────────────────────────▶  27 pods, one per subject
                                                                         → /data/results/*/*/fold_XX.json
 kubectl cp ◀──────────────────────────────── aggregate + figures (pvc-shell pod)
 commit reports/ + evidence/
```

## One-command run (what produced the reported results)

```bash
# once: Kaggle > Settings > API > Create New Token, upload kaggle.json to your JupyterHub home
cd ~/project1/eeg-emotion-nautilus
bash scripts/nautilus_all.sh
```

[`scripts/nautilus_all.sh`](scripts/nautilus_all.sh) automates steps 1–8 below. It stores the Kaggle key as a Kubernetes Secret, pushes the repo, waits for the CI image of that commit, and pins every Job to that image tag. It then runs [`k8s/prep-job.yaml`](k8s/prep-job.yaml), which downloads GAMEEMO straight onto the PVC (the 5 GB JupyterHub home is too small) and extracts features, then runs the 27-pod experiment Job. Finally it aggregates the results, draws the figures, copies results and logs into `reports/` and `evidence/logs/`, and commits and pushes them. Progress is logged to `evidence/logs/run_all.log`.

## Step by step

All commands below run in a JupyterHub terminal, which already has `kubectl` configured for the namespace. Set a shortcut first:

```bash
alias k='kubectl -n gp-engine-mizzou-dsa-cloud'
```

## 1. Build the image (GitLab CI)

Every push to `main` on Nautilus GitLab runs `.gitlab-ci.yml`: Kaniko builds the `Dockerfile` without a Docker daemon (pods cannot run privileged `docker build`) and pushes the image tagged `latest` and `$CI_COMMIT_SHORT_SHA`.

```bash
cd ~/project1/eeg-emotion-nautilus
git push nautilus main        # authenticate with a personal access token (write_repository), never put it in the URL
```

Wait for **Build → Pipelines** to pass, then check **Deploy → Container Registry**. The image holds the code only; `.dockerignore` keeps datasets, `.npz` files and credentials out of it.

## 2. Smoke-test the image (synthetic data, ~1 min)

```bash
k create -f k8s/smoke-test-pod.yaml
k logs -f pod-bxnwx2-smoke          # ends with an aggregate table
k delete pod pod-bxnwx2-smoke
```

## 3. Get GAMEEMO and extract features (on JupyterHub)

GAMEEMO's license is "copyright-authors", so it is downloaded by each user and never committed or baked into the image.

```bash
pip install --upgrade kaggle                       # ~/.kaggle/kaggle.json, chmod 600
kaggle datasets download -d wajahat1064/emotion-recognition-using-eeg-and-computer-games -p ~/project1/gameemo --unzip
python main.py --dataset gameemo --data-dir ~/project1/gameemo --inspect     # 112 recordings found; S26 has no usable 14-channel copy, so 27 subjects are used
python main.py --dataset gameemo --data-dir ~/project1/gameemo --extract ~/project1/gameemo_de.npz
```

Feature extraction is light (about a minute), so it runs on JupyterHub; only the small `.npz` (≈16.5k windows × 70 features) goes to the cluster.

## 4. Put the features on the PVC

The JupyterHub home directory is not the PVC, so copy through a short-lived helper pod:

```bash
k create -f k8s/pvc-shell-pod.yaml
k wait --for=condition=Ready pod/pod-bxnwx2-pvc-shell --timeout=300s
k cp ~/project1/gameemo_de.npz pod-bxnwx2-pvc-shell:/data/gameemo_de.npz
k exec pod-bxnwx2-pvc-shell -- ls -la /data
```

Keep this pod for steps 6–7 (it exits by itself after 3 hours).

## 5. Run all experiments (Indexed Job, 27 pods)

```bash
k create -f k8s/gameemo-job.yaml
k get pods -l job-name=job-bxnwx2-gameemo -o wide        # screenshot: evidence/
k logs job-bxnwx2-gameemo-0-xxxxx                        # any pod; name from the line above
k get job job-bxnwx2-gameemo                             # COMPLETIONS 27/27 when done
```

Pod *i* runs `scripts/run_index.sh i`: LOSO and the within-subject time-block split for subject *i* with logistic regression, RBF SVM and PCA+MLP; LOSO with per-subject z-scoring (SVM, MLP); the random-window fold *i* for *i* < 5; and the pooled split on pod 0. Each run writes `/data/results/<protocol>/<run>/fold_XX.json`.

Save the logs as evidence before the Job is cleaned up:

```bash
mkdir -p evidence/logs
for p in $(k get pods -l job-name=job-bxnwx2-gameemo -o name); do k logs $p > evidence/logs/$(basename $p).log; done
k get pods -l job-name=job-bxnwx2-gameemo -o wide > evidence/logs/pods.txt
k describe job job-bxnwx2-gameemo > evidence/logs/job-describe.txt
```

## 6. Aggregate and draw figures (in the helper pod)

```bash
k exec pod-bxnwx2-pvc-shell -- python main.py --aggregate --results-dir /data/results
k exec pod-bxnwx2-pvc-shell -- python scripts/make_figures.py --results-dir /data/results --out-dir /data/reports
```

## 7. Copy results back and commit them

```bash
k cp pod-bxnwx2-pvc-shell:/data/reports reports
k cp pod-bxnwx2-pvc-shell:/data/results reports/fold_results
git add reports evidence && git commit -m "Add GAMEEMO results and execution evidence" && git push nautilus main
```

Fold JSON files contain only metrics (accuracy, F1, confusion matrices), not EEG data, so they are safe to publish.

## 8. Clean up

```bash
k delete job job-bxnwx2-gameemo
k delete pod pod-bxnwx2-pvc-shell
k get pods                                  # nothing of ours left running
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ImagePullBackOff` | CI has not finished, or the project/registry is private: make it public or add an image pull secret. |
| Pod `Pending` | `k describe pod <name>`: usually the PVC name is wrong or the cluster is busy; 1 CPU pods normally schedule within a minute. |
| `No such file: /data/gameemo_de.npz` | Step 4 was skipped, or copied into a different PVC. |
| `git push` 403 | The token needs `write_repository`, and a project token needs the Maintainer role. |
| `HTTP Basic: Access denied` | Token expired or revoked; create a new one. |
