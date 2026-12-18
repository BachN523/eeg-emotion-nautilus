#!/usr/bin/env bash
# One command for the whole Nautilus run, from a JupyterHub terminal:
#   push -> wait for the CI image -> download + features (prep Job) -> 28-pod experiment Job
#   -> aggregate + figures -> copy results/logs into reports/ and evidence/ -> commit + push.
#
#   bash scripts/nautilus_all.sh            # needs ~/kaggle.json (or ~/.kaggle/kaggle.json)
#
# Every Job runs the image built from the current commit (tag = 8-char commit SHA), and all
# output is also written to evidence/logs/run_all.log.
set -uo pipefail
NS=gp-engine-mizzou-dsa-cloud
REG=gitlab-registry.nrp-nautilus.io/bxnwx2/eeg-emotion-nautilus
API=https://gitlab.nrp-nautilus.io/api/v4/projects/bxnwx2%2Feeg-emotion-nautilus
cd "$(dirname "$0")/.."
mkdir -p evidence/logs
LOG=evidence/logs/run_all.log
k() { kubectl -n "$NS" "$@"; }
log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }
die() { log "STOPPED: $*"; exit 1; }

job_done() {  # name, expected completions, timeout (min). Polls until success/failure.
  local name=$1 want=$2 end=$(( $(date +%s) + $3 * 60 )) s f failed
  while :; do
    s=$(k get job "$name" -o jsonpath='{.status.succeeded}' 2>/dev/null)
    f=$(k get job "$name" -o jsonpath='{.status.failed}' 2>/dev/null)
    failed=$(k get job "$name" -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}' 2>/dev/null)
    log "$name: ${s:-0}/$want pods succeeded, ${f:-0} failed attempts"
    [ "${s:-0}" -ge "$want" ] && return 0
    [ "$failed" = "True" ] && return 1
    [ "$(date +%s)" -gt "$end" ] && return 1
    sleep 30
  done
}
retry() {  # the API server can refuse writes for a while (e.g. "etcdserver: database space exceeded")
  local i
  for i in $(seq 1 40); do
    "$@" && return 0
    log "cluster refused the request (attempt $i/40); retrying in 60 s"
    sleep 60
  done
  return 1
}
create_pinned() { sed "s#$REG:latest#$IMAGE#" "$1" | k create -f - | tee -a "$LOG"; return "${PIPESTATUS[1]}"; }
create_job() {  # manifest: replace any old copy, pin the image to this commit
  local name
  name=$(awk '/^  name:/{print $2; exit}' "$1")
  k delete job "$name" --ignore-not-found --wait=true >/dev/null
  retry create_pinned "$1" || die "could not create $name"
}

log "=== Nautilus run started (commit $(git rev-parse --short=8 HEAD))"

# --- 0. Kaggle key -> Kubernetes Secret (never committed, never in the image)
# Either a new-style access token (~/.kaggle/access_token, "KGAT_...") or a legacy kaggle.json.
if [ -s "$HOME/.kaggle/access_token" ]; then
  SECRET_ARG="--from-file=access_token=$HOME/.kaggle/access_token"
  log "using Kaggle access token ~/.kaggle/access_token"
else
  KJ=""
  for f in "$HOME/.kaggle/kaggle.json" "$HOME/kaggle.json"; do
    [ -f "$f" ] && KJ=$f && break
  done
  # Browsers rename repeat downloads ("kaggle (1).json"); look anywhere in the home folder.
  [ -n "$KJ" ] || KJ=$(find "$HOME" -maxdepth 4 -iname 'kaggle*.json' -not -path '*/.ipynb_checkpoints/*' 2>/dev/null | head -1)
  [ -n "$KJ" ] || die "no Kaggle credentials: put an access token in ~/.kaggle/access_token or upload kaggle.json"
  grep -q '"key"' "$KJ" || die "$KJ is not a Kaggle API key file (expected {\"username\": ..., \"key\": ...})"
  SECRET_ARG="--from-file=kaggle.json=$KJ"
  log "using Kaggle key file $KJ"
fi
make_secret() {
  k create secret generic bxnwx2-kaggle "$SECRET_ARG" --dry-run=client -o yaml | k apply -f - >/dev/null
}
# Only the first download needs the key (the dataset then stays on the PVC), so a failure here is not fatal.
retry make_secret || log "WARNING: could not store the Kaggle secret; fine if GAMEEMO is already on the PVC"
log "Kaggle secret ready"

# --- 1. Push and wait for the CI image of this commit
git push nautilus main 2>&1 | tee -a "$LOG" || die "git push failed: a 500 error means GitLab is down (retry later); 403 means the token lacks write_repository"
SHA=$(git rev-parse HEAD)
IMAGE=$REG:${SHA:0:8}
log "waiting for the GitLab CI pipeline that builds $IMAGE"
unknown=0
for _ in $(seq 1 60); do
  st=$(curl -fsS "$API/pipelines?sha=$SHA" 2>/dev/null \
       | python3 -c 'import sys,json; p=json.load(sys.stdin); print(p[0]["status"] if p else "pending")' 2>/dev/null) || st=unknown
  log "pipeline: $st"
  case $st in
    success) break ;;
    failed|canceled) die "CI pipeline $st: open GitLab > Build > Pipelines" ;;
    unknown) unknown=$((unknown + 1)); if [ $unknown -ge 3 ]; then log "cannot read pipeline status; waiting 7 min for the build"; sleep 420; break; fi ;;
  esac
  sleep 20
done

# --- 2. Download GAMEEMO onto the PVC and extract features
create_job k8s/prep-job.yaml
job_done job-bxnwx2-prep 1 45; ok=$?
k logs job/job-bxnwx2-prep > evidence/logs/prep.log 2>&1
tail -25 evidence/logs/prep.log | tee -a "$LOG"
[ $ok -eq 0 ] || die "prep Job failed: send evidence/logs/prep.log to Claude"

# --- 3. All experiments: one pod per subject (27 usable subjects)
create_job k8s/gameemo-job.yaml
sleep 90
k get pods -l job-name=job-bxnwx2-gameemo -o wide > evidence/logs/pods_running.txt 2>&1
log "pods after 90 s:"; tee -a "$LOG" < evidence/logs/pods_running.txt
WANT=$(awk '/^  completions:/{print $2; exit}' k8s/gameemo-job.yaml)
# Sample actual CPU/memory use of the pods every 30 s (compare with the 1 CPU / 2 GiB request).
( while :; do
    { echo "== $(date '+%H:%M:%S')"; k top pods -l job-name=job-bxnwx2-gameemo --no-headers 2>&1; } >> evidence/logs/top_pods.txt
    sleep 30
  done ) &
TOP_PID=$!
job_done job-bxnwx2-gameemo "$WANT" 120; ok=$?
kill "$TOP_PID" 2>/dev/null
k get job job-bxnwx2-gameemo -o jsonpath='start={.status.startTime} completion={.status.completionTime} succeeded={.status.succeeded}{"\n"}' \
  > evidence/logs/job_times.txt 2>&1
log "job timing: $(cat evidence/logs/job_times.txt)"
k get pods -l job-name=job-bxnwx2-gameemo -o wide > evidence/logs/pods_final.txt 2>&1
k describe job job-bxnwx2-gameemo > evidence/logs/job_describe.txt 2>&1
mkdir -p evidence/logs/pods
for p in $(k get pods -l job-name=job-bxnwx2-gameemo -o name); do
  k logs "$p" > "evidence/logs/pods/$(basename "$p").log" 2>&1
done
[ $ok -eq 0 ] || log "WARNING: experiment Job did not fully succeed; collecting whatever finished"

# --- 4. Aggregate + figures in a helper pod, copy everything back
k delete pod pod-bxnwx2-pvc-shell --ignore-not-found --wait=true >/dev/null
retry create_pinned k8s/pvc-shell-pod.yaml >/dev/null || die "could not create the helper pod"
k wait --for=condition=Ready pod/pod-bxnwx2-pvc-shell --timeout=600s >/dev/null || die "helper pod did not start"
k exec pod-bxnwx2-pvc-shell -- python main.py --aggregate --results-dir /data/results 2>&1 | tee evidence/logs/aggregate.txt | tee -a "$LOG"
k exec pod-bxnwx2-pvc-shell -- python scripts/make_figures.py --results-dir /data/results --out-dir /data/reports 2>&1 | tee -a "$LOG"
rm -rf reports
k cp pod-bxnwx2-pvc-shell:/data/reports reports >/dev/null
k cp pod-bxnwx2-pvc-shell:/data/results reports/fold_results >/dev/null
k exec pod-bxnwx2-pvc-shell -- ls -la /data > evidence/logs/pvc_listing.txt 2>&1
k delete pod pod-bxnwx2-pvc-shell --wait=false >/dev/null
log "results copied: $(find reports -name 'fold_*.json' | wc -l) fold files, $(ls reports/figures 2>/dev/null | wc -l) figure files"

# --- 5. Commit and push results + evidence
git add reports evidence
git commit -q -m "Add GAMEEMO results and Nautilus execution evidence" && log "committed results"
git push nautilus main 2>&1 | tee -a "$LOG" || log "push failed: run 'git push nautilus main' yourself"
log "=== done. Tell Claude: results are pushed."
