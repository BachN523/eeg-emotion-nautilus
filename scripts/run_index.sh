#!/bin/sh
# Every experiment owned by one pod of the Indexed Job (k8s/gameemo-job.yaml).
# Pod i holds out subject i for LOSO and within_block, runs random_window fold i
# when i < 5, and runs the single pooled split when i == 0.
#
#   sh scripts/run_index.sh 3          # locally, pod index 3
#   JOB_COMPLETION_INDEX is set by Kubernetes inside the Job.
set -eu
i=${1:-${JOB_COMPLETION_INDEX:-0}}
F=${FEATURES:-/data/gameemo_de.npz}
R=${RESULTS:-/data/results}
echo "pod index $i on $(hostname), features $F, results $R"

run() { python main.py --features "$F" --results-dir "$R" "$@"; }

for m in logreg svm mlp; do
  run --protocol loso --fold "$i" --model "$m"
  run --protocol within_block --fold "$i" --model "$m"
  if [ "$i" -lt 5 ]; then
    run --protocol random_window --fold "$i" --model "$m"
  fi
  if [ "$i" -eq 0 ]; then
    run --protocol pooled --fold 0 --model "$m"
  fi
done
# Per-subject z-scoring: uses the held-out subject's unlabeled features (reported separately).
run --protocol loso --fold "$i" --model svm --subject-norm
run --protocol loso --fold "$i" --model mlp --subject-norm
echo "pod index $i done"
