#!/usr/bin/env bash
# Fallback: run the same experiments inside the (already running) Nautilus JupyterHub pod, used when
# the cluster API refused new objects ("etcdserver: mvcc: database space exceeded").
# Same code, features and protocols as k8s/gameemo-job.yaml; folds run as parallel processes
# instead of pods.
#
#   bash scripts/jupyter_fallback.sh
set -uo pipefail
cd "$(dirname "$0")/.."
SCRATCH=${SCRATCH:-/tmp/gameemo}
FEATURES=$HOME/project1/gameemo_de.npz
RESULTS=$SCRATCH/results
LOGDIR=evidence/logs/jupyter_fallback
mkdir -p "$LOGDIR" "$SCRATCH"
LOG=$LOGDIR/run.log
log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }
die() { log "STOPPED: $*"; exit 1; }

# CPUs this pod may use (cgroup quota), at most 16
N=$(python3 - <<'EOF'
import os
n = os.cpu_count() or 1
try:
    q, p = open("/sys/fs/cgroup/cpu.max").read().split()
    if q != "max": n = max(1, int(int(q) / int(p)))
except Exception:
    try:
        q = int(open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read()); p = int(open("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read())
        if q > 0: n = max(1, q // p)
    except Exception: pass
print(min(n, 16))
EOF
)
log "=== JupyterHub fallback on $(hostname): $N parallel workers, commit $(git rev-parse --short=8 HEAD)"
df -h "$SCRATCH" | tail -1 | tee -a "$LOG"

python3 -c "import numpy, scipy, sklearn, pandas, matplotlib" 2>/dev/null || {
  log "installing Python requirements"; pip install -q --user -r requirements.txt || die "pip install failed"; }

# --- 1. Download (once) and keep only the preprocessed recordings
if [ ! -f "$FEATURES" ]; then
  if [ ! -f "$SCRATCH/raw/.done" ]; then
    command -v kaggle >/dev/null || pip install -q --user kaggle six || die "cannot install kaggle"
    export PATH=$HOME/.local/bin:$PATH
    [ -s "$HOME/.kaggle/access_token" ] && export KAGGLE_API_TOKEN="$(cat "$HOME/.kaggle/access_token")"
    log "downloading GAMEEMO to $SCRATCH (about 1.7 GB)"
    kaggle datasets download -d wajahat1064/emotion-recognition-using-eeg-and-computer-games -p "$SCRATCH" \
      || die "Kaggle download failed"
    python3 - "$SCRATCH" <<'EOF' || exit 1
import sys, os, zipfile, glob
scratch = sys.argv[1]
zp = glob.glob(os.path.join(scratch, "*.zip"))[0]
with zipfile.ZipFile(zp) as z:
    names = [n for n in z.namelist() if "Preprocessed EEG Data/" in n and n.lower().endswith((".csv", ".mat"))]
    for n in names:
        z.extract(n, os.path.join(scratch, "raw"))
print(f"extracted {len(names)} preprocessed files")
os.remove(zp)
open(os.path.join(scratch, "raw", ".done"), "w").close()
EOF
  fi
  log "extracting features"
  python3 main.py --dataset gameemo --data-dir "$SCRATCH/raw" --extract "$FEATURES" 2>&1 | tee "$LOGDIR/extract.log" | tee -a "$LOG"
  [ -f "$FEATURES" ] || die "feature extraction failed (see $LOGDIR/extract.log)"
fi

# --- 2. One fold per subject, N at a time (same script the Job pods run)
rm -rf "$RESULTS"
log "running one fold per subject with $N workers"
start=$(date +%s)
NSUBJ=$(python3 -c "import numpy as np; print(len(np.unique(np.load('$FEATURES')['subj'])))")
log "$NSUBJ subjects in the feature file"
seq 0 $((NSUBJ - 1)) | OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 FEATURES=$FEATURES RESULTS=$RESULTS \
  xargs -P "$N" -I{} sh -c 'sh scripts/run_index.sh {} > '"$LOGDIR"'/fold_{}.log 2>&1 && echo "fold {} done" || echo "fold {} FAILED"' \
  | while read -r line; do log "$line"; done
log "all folds finished in $(( ($(date +%s) - start) / 60 )) min"

# --- 3. Aggregate, figures, commit
python3 main.py --aggregate --results-dir "$RESULTS" 2>&1 | tee "$LOGDIR/aggregate.txt" | tee -a "$LOG"
rm -rf reports
python3 scripts/make_figures.py --results-dir "$RESULTS" --out-dir reports 2>&1 | tee -a "$LOG"
cp -r "$RESULTS" reports/fold_results
git add reports evidence
git commit -q -m "Add GAMEEMO results (JupyterHub fallback run) and evidence" && log "committed results"
git push nautilus main 2>&1 | tee -a "$LOG" || log "push failed: run 'git push nautilus main' yourself"
log "=== done. Tell Claude: fallback results are pushed."
