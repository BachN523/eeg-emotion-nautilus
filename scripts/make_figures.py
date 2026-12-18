#!/usr/bin/env python3
"""Figures and LaTeX tables for the report, from the per-fold JSON files main.py writes.

    python scripts/make_figures.py --results-dir results --out-dir reports

Writes to OUT_DIR:
  figures/protocol_comparison.{pdf,png}  mean accuracy per protocol and model (the leakage gap)
  figures/per_subject.{pdf,png}          LOSO vs within-subject accuracy for every subject
  figures/confusion.{pdf,png}            row-normalized confusion matrices, random-window vs LOSO
  results_table.tex                      booktabs table for the report
  summary_long.csv                       one row per (protocol, run) with mean / sd / n
"""

import argparse
import glob
import json
import os
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

# Palette: categorical slots 1-3 and the blue ramp of the reference chart palette; neutral inks.
MODEL_COLORS = {"logreg": "#2a78d6", "svm": "#eb6834", "mlp": "#1baf7a"}
MODEL_LABELS = {"logreg": "Logistic regression", "svm": "RBF SVM", "mlp": "PCA + MLP"}
INK, INK2, MUTED, GRID, AXIS, SURFACE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", "#fcfcfb"
BLUES = LinearSegmentedColormap.from_list("blues", ["#f4f8fd", "#cde2fb", "#86b6ef", "#2a78d6", "#184f95", "#0d366b"])

PROTOCOL_ORDER = [  # (protocol, subject_norm, axis label, table label)
    ("random_window", False, "Random\nwindows", "Random windows (leaky)"),
    ("pooled", False, "Pooled\nrecordings", "Pooled recordings"),
    ("within_block", False, "Within-subj.\ntime block", "Within-subject time block"),
    ("loso", False, "LOSO", "Leave-one-subject-out"),
    ("loso", True, "LOSO +\nsubj. z-score", "LOSO + subject z-score"),
]


def legend_above(ax, ncol):
    ax.legend(ncol=ncol, loc="lower left", bbox_to_anchor=(0, 1.01), fontsize=8, handlelength=1,
              handleheight=1, handletextpad=0.4, columnspacing=1.2, borderaxespad=0)

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.titlecolor": INK, "axes.titlesize": 10,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": "white",
    "axes.facecolor": "white", "legend.frameon": False, "savefig.bbox": "tight",
})


def load(results_dir):
    runs = defaultdict(list)
    for path in glob.glob(os.path.join(results_dir, "*", "*", "fold_*.json")):
        with open(path) as fh:
            r = json.load(fh)
        runs[(r["protocol"], r["model"], bool(r.get("subject_norm")))].append(r)
    if not runs:
        raise SystemExit(f"No fold results under {results_dir}")
    return runs


def chance_line(ax, n_classes):
    ax.axhline(1 / n_classes, color=MUTED, lw=1, ls=(0, (4, 3)), zorder=1)
    ax.text(ax.get_xlim()[1], 1 / n_classes, f" chance ({1 / n_classes:.0%})", color=MUTED,
            va="center", ha="left", fontsize=8)


def save(fig, out_dir, name):
    os.makedirs(os.path.join(out_dir, "figures"), exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(out_dir, "figures", f"{name}.{ext}"), dpi=200)
    plt.close(fig)


def protocol_comparison(runs, out_dir, n_classes):
    models = [m for m in MODEL_COLORS if any(k[1] == m for k in runs)]
    groups = [g for g in PROTOCOL_ORDER if any((g[0], m, g[1]) in runs for m in models)]
    fig, ax = plt.subplots(figsize=(6.6, 3.0))
    width = 0.8 / len(models)
    for j, m in enumerate(models):
        xs, means, sds = [], [], []
        for i, (p, sn, *_) in enumerate(groups):
            rs = runs.get((p, m, sn))
            if rs:
                v = np.array([r["window_accuracy"] for r in rs])
                xs.append(i + (j - (len(models) - 1) / 2) * width)
                means.append(v.mean())
                sds.append(v.std(ddof=1) if len(v) > 1 else 0)
        ax.bar(xs, means, width, color=MODEL_COLORS[m], edgecolor="white", linewidth=1.5,
               label=MODEL_LABELS[m], zorder=2)
        ax.errorbar(xs, means, yerr=sds, fmt="none", ecolor=INK2, elinewidth=1, capsize=0, zorder=3)
    ax.set_xticks(range(len(groups)), [g[2] for g in groups], fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("Window accuracy\n(mean ± SD over folds)")
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.grid(axis="y", color=GRID, lw=0.6, zorder=0)
    ax.tick_params(axis="x", length=0)
    chance_line(ax, n_classes)
    legend_above(ax, len(models))
    save(fig, out_dir, "protocol_comparison")


def per_subject(runs, out_dir, n_classes):
    # Use the model with the best mean LOSO accuracy (without subject z-scoring).
    loso = {m: rs for (p, m, sn), rs in runs.items() if p == "loso" and not sn}
    if not loso:
        return None
    best = max(loso, key=lambda m: np.mean([r["window_accuracy"] for r in loso[m]]))
    lo = {r["test_subject"]: r["window_accuracy"] for r in loso[best]}
    wb = {r["test_subject"]: r["window_accuracy"] for r in runs.get(("within_block", best, False), [])}
    subjects = sorted(lo, key=lambda s: lo[s])
    x = np.arange(len(subjects))
    fig, ax = plt.subplots(figsize=(6.6, 2.6))
    for s_i, s in enumerate(subjects):  # thin connector shows each subject's gap
        if s in wb:
            ax.plot([s_i, s_i], [lo[s], wb[s]], color=GRID, lw=1.5, zorder=1)
    if wb:
        ax.scatter([i for i, s in enumerate(subjects) if s in wb], [wb[s] for s in subjects if s in wb],
                   s=28, color=MODEL_COLORS["logreg"], edgecolor="white", linewidth=1, zorder=3,
                   label="Within-subject (time block)")
    ax.scatter(x, [lo[s] for s in subjects], s=28, color=MODEL_COLORS["svm"], edgecolor="white",
               linewidth=1, zorder=3, label="Leave-one-subject-out")
    ax.set_xticks(x, [f"S{s:02d}" for s in subjects], rotation=90, fontsize=7)
    ax.set_xlim(-0.8, len(subjects) - 0.2)
    ax.set_ylim(0, 1.02)
    ax.set_ylabel(f"Window accuracy ({MODEL_LABELS[best]})")
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
    ax.grid(axis="y", color=GRID, lw=0.6, zorder=0)
    ax.tick_params(axis="x", length=0)
    chance_line(ax, n_classes)
    legend_above(ax, 2)
    save(fig, out_dir, "per_subject")
    return best


def confusion(runs, out_dir, model, class_names):
    panels = [("random_window", "Random windows (leaky)"), ("loso", "Leave-one-subject-out")]
    panels = [(p, t) for p, t in panels if (p, model, False) in runs]
    if not panels:
        return
    fig, axes = plt.subplots(1, len(panels), figsize=(3.1 * len(panels) + 0.4, 2.9))
    axes = np.atleast_1d(axes)
    for ax, (p, title) in zip(axes, panels):
        cm = np.sum([np.array(r["confusion_matrix"]) for r in runs[(p, model, False)]], axis=0).astype(float)
        cm = cm / np.maximum(cm.sum(axis=1, keepdims=True), 1)
        ax.imshow(cm, cmap=BLUES, vmin=0, vmax=1)
        for i in range(len(cm)):
            for j in range(len(cm)):
                ax.text(j, i, f"{cm[i, j]:.0%}", ha="center", va="center", fontsize=8,
                        color="white" if cm[i, j] > 0.55 else INK)
        ax.set_xticks(range(len(class_names)), class_names, fontsize=8)
        ax.set_yticks(range(len(class_names)), class_names, fontsize=8)
        ax.set_xlabel("Predicted")
        ax.set_title(f"{title}\n{MODEL_LABELS[model]}", fontsize=9)
        for side in ax.spines.values():
            side.set_visible(False)
        ax.tick_params(length=0)
    axes[0].set_ylabel("True")
    fig.tight_layout()
    save(fig, out_dir, "confusion")


def tables(runs, out_dir):
    rows, csv = [], ["protocol,model,subject_norm,folds,window_acc_mean,window_acc_sd,macro_f1_mean,macro_f1_sd,"
                     "trial_acc_mean,trial_acc_sd"]
    for p, sn, _, label in PROTOCOL_ORDER:
        for m in MODEL_COLORS:
            rs = runs.get((p, m, sn))
            if not rs:
                continue
            stats = []
            for key in ("window_accuracy", "macro_f1", "trial_accuracy"):
                v = np.array([r[key] for r in rs])
                stats.append((v.mean(), v.std(ddof=1) if len(v) > 1 else 0.0))
            csv.append(",".join([p, m, str(sn), str(len(rs))] + [f"{a:.4f},{b:.4f}" for a, b in stats]))
            cells = " & ".join(f"{100 * a:.1f} $\\pm$ {100 * b:.1f}" for a, b in stats)
            rows.append(f"{label} & {MODEL_LABELS[m]} & {len(rs)} & {cells} \\\\")
    tex = ["\\begin{tabular}{llrccc}", "\\toprule",
           "Protocol & Model & Folds & Window acc. (\\%) & Macro-F1 (\\%) & Recording acc. (\\%) \\\\",
           "\\midrule", *rows, "\\bottomrule", "\\end{tabular}"]
    with open(os.path.join(out_dir, "results_table.tex"), "w") as fh:
        fh.write("\n".join(tex) + "\n")
    with open(os.path.join(out_dir, "summary_long.csv"), "w") as fh:
        fh.write("\n".join(csv) + "\n")


def runtime_summary(runs, out_dir):
    """Compute cost per run from the runtime and host (pod name) each fold JSON records."""
    rows = ["protocol,model,subject_norm,folds,mean_runtime_s,total_cpu_s,distinct_hosts"]
    total, hosts = 0.0, set()
    for (p, m, sn), rs in sorted(runs.items()):
        t = [r["runtime_seconds"] for r in rs]
        total += sum(t)
        hosts |= {r["host"] for r in rs}
        rows.append(f"{p},{m},{sn},{len(rs)},{np.mean(t):.1f},{sum(t):.1f},{len({r['host'] for r in rs})}")
    with open(os.path.join(out_dir, "runtime_summary.csv"), "w") as fh:
        fh.write("\n".join(rows) + "\n")
    print(f"total single-CPU compute: {total / 60:.1f} min over {sum(len(r) for r in runs.values())} fits "
          f"on {len(hosts)} distinct hosts/pods")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--results-dir", default="results")
    p.add_argument("--out-dir", default="reports")
    args = p.parse_args()
    runs = load(args.results_dir)
    any_run = next(iter(runs.values()))[0]
    class_names = list(any_run["per_class_recall"])
    os.makedirs(args.out_dir, exist_ok=True)
    protocol_comparison(runs, args.out_dir, len(class_names))
    best = per_subject(runs, args.out_dir, len(class_names))
    confusion(runs, args.out_dir, best or "svm", class_names)
    tables(runs, args.out_dir)
    runtime_summary(runs, args.out_dir)
    print(f"wrote figures and tables to {args.out_dir} (per-subject/confusion model: {best})")


if __name__ == "__main__":
    main()
