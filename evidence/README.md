# Execution evidence

Everything here comes from the Nautilus run on 2026-12-18 (UTC), produced by `scripts/nautilus_all.sh` at commit `21ebf8e0`.

## Screenshots

| File | Shows |
|---|---|
| `screenshots/ci_build_job.png` | GitLab CI `build-and-push-job` passed: Kaniko pushed `eeg-emotion-nautilus:21ebf8e0` and `:latest` to the NRP registry |
| `screenshots/pods_running_1.png` | The 27 pods of `job-bxnwx2-gameemo` scheduled on nodes across NRP (SDSC, UCSC, Calit2, OSU, SDSU, UAH, …) |
| `screenshots/pods_running_2.png` | Pods Running/Completed, 18/27 → 24/27 succeeded, 0 restarts |
| `screenshots/job_completed.png` | 27/27 pods succeeded, 0 failed attempts; Job start 03:33:16Z, completion 03:41:21Z |

## Logs (`logs/`)

| File | Contents |
|---|---|
| `run_all.log` | Full driver log: CI wait, prep Job, experiment Job progress, aggregate table, commit |
| `prep.log` | Prep Job: dataset listing on the PVC, recordings found and skipped (S26), feature extraction |
| `pods_running.txt`, `pods_final.txt` | `kubectl get pods -o wide` during and after the Job (pod → node) |
| `pods/*.log` | Output of the experiment pods (every fold's accuracy line). 21 of 27: the six pods on `ry-gpu-08.sdsc` (indices 0, 1, 2, 6, 7, 22) were gone from the cluster when logs were collected, but their fold results are in `reports/fold_results/` and they appear in `pods_running.txt` and the screenshots |
| `job_describe.txt`, `job_times.txt` | `kubectl describe job` and the Job's start/completion times |
| `top_pods.txt` | `kubectl top pods` every 30 s: 0.93–1.00 CPU and 71–174 MiB per pod (request: 1 CPU / 2 GiB) |
| `aggregate.txt` | Mean ± SD of every protocol × model, as printed by `main.py --aggregate` |
| `pvc_listing.txt` | Contents of the PVC (`/data`) after the run |
| `jupyter_fallback/` | Cross-check run inside the JupyterHub pod during the cluster API outage (not used for reported numbers) |

Results themselves are in [`../reports/`](../reports): `fold_results/` (one JSON per fold), `results_table.tex`, `summary_long.csv`, `runtime_summary.csv` and `figures/`.
