#!/usr/bin/env python3
"""Leak-free EEG emotion recognition (GAMEEMO, with SEED-IV support).

Runs ONE fold of ONE evaluation protocol, so every fold can be its own pod
in a Kubernetes Indexed Job on Nautilus (see k8s/).

Examples
--------
  # Smoke test on synthetic GAMEEMO-shaped data (no dataset needed)
  python main.py --synthetic /tmp/gameemo_synth --protocol loso --fold 0

  # Extract differential-entropy features from GAMEEMO once (writes a small .npz)
  python main.py --dataset gameemo --data-dir ~/project1/gameemo --extract gameemo_de.npz

  # One leave-one-subject-out fold from the cached features
  python main.py --features /data/gameemo_de.npz --protocol loso --fold 3 --model svm

  # Summarize every fold written so far
  python main.py --aggregate --results-dir /data/results
"""

import argparse
import glob
import json
import os
import re
import socket
import sys
import time
from collections import Counter, defaultdict

import numpy as np
from scipy.io import loadmat, savemat
from scipy.signal import butter, sosfiltfilt
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, recall_score
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

PROTOCOLS = ("random_window", "pooled", "within_block", "loso", "within", "loso_clip")
N_RANDOM_FOLDS = 5          # random_window: 5-fold CV over shuffled windows (the leaky baseline)
BLOCK_TRAIN_FRAC = 0.7      # within_block: first 70% of every recording trains, the rest tests

# Frequency bands used for differential entropy (same as the SEED datasets).
BANDS = {"delta": (1, 4), "theta": (4, 8), "alpha": (8, 14), "beta": (14, 31), "gamma": (31, 50)}

# GAMEEMO: 28 subjects, 14-channel Emotiv EPOC+ at 128 Hz, one 5-minute recording per game.
GAMEEMO_CLASSES = ["boring", "calm", "horror", "funny"]  # games G1..G4
GAMEEMO_CHANNELS = ["AF3", "AF4", "F3", "F4", "F7", "F8", "FC5", "FC6", "O1", "O2", "P7", "P8", "T7", "T8"]
GAMEEMO_FS = 128

# SEED-IV trial labels per session, from the dataset ReadMe. 0 = neutral, 1 = sad, 2 = fear, 3 = happy
SEED_CLASSES = ["neutral", "sad", "fear", "happy"]
SESSION_LABELS = {
    1: [1, 2, 3, 0, 2, 0, 0, 1, 0, 1, 2, 1, 1, 1, 2, 3, 2, 2, 3, 3, 0, 3, 0, 3],
    2: [2, 1, 3, 0, 0, 2, 0, 2, 3, 3, 2, 3, 2, 0, 1, 1, 2, 1, 0, 3, 0, 1, 3, 1],
    3: [1, 2, 2, 1, 3, 3, 3, 1, 1, 2, 1, 0, 2, 3, 3, 0, 2, 3, 0, 0, 2, 0, 1, 0],
}
N_TRAIN_TRIALS = 16  # SEED-IV standard split: trials 1-16 train, 17-24 test


# ----------------------------------------------------------------------------
# GAMEEMO: raw CSV -> differential-entropy features
# ----------------------------------------------------------------------------
def differential_entropy(signal, fs, win_s, step_s):
    """signal (samples, channels) -> DE features (windows, channels * bands).

    Each band is isolated with a zero-phase Butterworth band-pass over the whole recording; for a
    band-limited Gaussian signal DE = 0.5 * log(2*pi*e*variance), computed per window.
    """
    win, step = int(win_s * fs), int(step_s * fs)
    per_band = []
    for lo, hi in BANDS.values():
        sos = butter(4, [lo, min(hi, 0.45 * fs)], btype="bandpass", fs=fs, output="sos")
        filt = sosfiltfilt(sos, signal, axis=0)
        windows = np.lib.stride_tricks.sliding_window_view(filt, win, axis=0)[::step]  # (W, ch, win)
        per_band.append(0.5 * np.log(2 * np.pi * np.e * (windows.var(axis=-1) + 1e-12)))
    return np.stack(per_band, axis=-1).reshape(per_band[0].shape[0], -1)  # (W, ch*5), channel-major


def find_gameemo_files(data_dir, variant):
    """Map (subject, game) -> file. The original release names files S01G1AllChannels.csv
    (preprocessed) and S01G1AllRawChannels.csv (raw); re-uploads vary, so any .csv/.mat whose
    name contains S<subject> ... G<game> is accepted, "raw" anywhere in the path marks raw data,
    and CSV is preferred over .mat. The folder layout does not matter."""
    files = {}
    data_dir = os.path.expanduser(data_dir)
    # os.walk, not glob("**"): glob skips dot-folders, and GAMEEMO keeps its CSVs in ".csv format/".
    for root, _, names in os.walk(data_dir):
        for name in names:
            stem, ext = os.path.splitext(name)
            m = re.search(r"S(\d{1,2})\D{0,12}?G(\d)", stem, re.I)
            if not m or ext.lower() not in (".csv", ".mat") or "sam" in stem.lower():
                continue
            path = os.path.join(root, name)
            # look for "raw" only below data_dir, so a folder like /data/gameemo_raw does not count
            if ("raw" in os.path.relpath(path, data_dir).lower()) != (variant == "raw"):
                continue
            files.setdefault((int(m.group(1)), int(m.group(2))), []).append(path)
    if not files:
        sys.exit(f"No GAMEEMO {variant} files (e.g. S01G1AllChannels.csv) under {data_dir}")
    # Several copies per recording (CSV + .mat, sometimes loose duplicates): try CSVs inside the
    # dataset's own folders first, then everything else.
    order = lambda p: (not p.lower().endswith(".csv"), "eeg data" not in p.lower(), p)
    return {k: sorted(v, key=order) for k, v in files.items()}


def read_gameemo_csv(path):
    if path.lower().endswith(".mat"):  # largest 2-D numeric array, oriented (samples, channels)
        arrays = [np.asarray(v) for k, v in loadmat(path).items() if not k.startswith("__")]
        arrays = [a for a in arrays if a.ndim == 2 and np.issubdtype(a.dtype, np.number)]
        a = max(arrays, key=lambda a: a.size).astype(float)
        return np.nan_to_num(a.T if a.shape[0] < a.shape[1] else a)
    import pandas as pd  # only needed for extraction
    for kwargs in ({}, {"sep": None, "engine": "python"}):  # second try sniffs the delimiter
        df = pd.read_csv(path, **kwargs)
        cols = {str(c).strip().upper(): c for c in df.columns}
        if all(ch in cols for ch in GAMEEMO_CHANNELS):
            return np.nan_to_num(df[[cols[ch] for ch in GAMEEMO_CHANNELS]].to_numpy(dtype=float))
    # unexpected header: keep the numeric, non-index columns (the caller checks the channel count)
    df = df[[c for c in df.columns if not str(c).startswith("Unnamed")]].select_dtypes("number")
    return np.nan_to_num(df.to_numpy(dtype=float))


def read_recording(candidates, min_samples):
    """First copy of a recording that has all 14 channels and enough samples, else None."""
    for path in candidates:
        try:
            sig = read_gameemo_csv(path)
        except Exception as exc:  # unreadable copy: try the next one
            print(f"warning: cannot read {path}: {exc}")
            continue
        if sig.ndim == 2 and sig.shape[1] == len(GAMEEMO_CHANNELS) and sig.shape[0] >= min_samples:
            return sig, path
        print(f"warning: skipping {path}: shape {sig.shape}, expected (samples, 14)")
    return None, None


def extract_gameemo(data_dir, variant="preprocessed", win_s=4.0, step_s=2.0):
    files = find_gameemo_files(data_dir, variant)
    X, y, subj, trial, widx, skipped = [], [], [], [], [], []
    for (s, g), candidates in sorted(files.items()):
        sig, _ = read_recording(candidates, int(win_s * GAMEEMO_FS))
        if sig is None:
            skipped.append(f"S{s:02d}G{g}")
            continue
        feats = differential_entropy(sig, GAMEEMO_FS, win_s, step_s)
        n = len(feats)
        X.append(feats)
        y += [g - 1] * n
        subj += [s] * n
        trial += [g] * n
        widx += list(range(n))
    subjects = sorted(set(subj))
    print(f"GAMEEMO ({variant}): {len(X)} recordings used, {len(subjects)} subjects, "
          f"{sum(len(x) for x in X)} windows x {X[0].shape[1]} features")
    if skipped:
        print(f"warning: {len(skipped)} recordings had no usable 14-channel copy and were skipped: {skipped}")
    n_overlap = int(np.ceil(win_s / step_s)) - 1  # neighbouring windows that share samples
    return {"X": np.vstack(X), "y": np.array(y), "subj": np.array(subj), "sess": np.ones(len(y), int),
            "trial": np.array(trial), "widx": np.array(widx), "class_names": np.array(GAMEEMO_CLASSES),
            "dataset": np.array("gameemo"), "overlap": np.array(n_overlap)}


# ----------------------------------------------------------------------------
# SEED-IV: precomputed .mat features (kept for when dataset access is granted)
# ----------------------------------------------------------------------------
def subject_id(path):
    """SEED-IV files are named <subject>_<date>.mat, e.g. 1_20160518.mat."""
    m = re.match(r"(\d+)_", os.path.basename(path))
    if not m:
        raise ValueError(f"Cannot parse a subject id from {path}")
    return int(m.group(1))


def trial_arrays(mat, prefix):
    """Map trial number -> array for keys like de_LDS1..de_LDS24 or eye_1..eye_24."""
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    return {int(m.group(1)): np.asarray(v, dtype=float)
            for k, v in mat.items() if (m := pattern.match(k))}


def orient_eye(arr, n_windows):
    """Return eye features as (windows, features), whichever way they were stored."""
    arr = arr.reshape(arr.shape[0], -1) if arr.ndim != 2 else arr
    if arr.shape[0] == n_windows:
        return arr
    if arr.shape[1] == n_windows:
        return arr.T
    return arr if arr.shape[0] >= arr.shape[1] else arr.T


def load_seed_iv(data_dir, modality="eeg", feature="de_LDS", eye_prefix="eye_"):
    """Load SEED-IV feature files into window-level arrays with subject/session/trial ids."""
    X, y, subj, sess, trial, widx = [], [], [], [], [], []
    mismatched = 0
    for session in (1, 2, 3):
        eeg_files = sorted(glob.glob(os.path.join(data_dir, "eeg_feature_smooth", str(session), "*.mat")))
        if not eeg_files:
            sys.exit(f"No EEG files in {data_dir}/eeg_feature_smooth/{session}/ (run with --inspect)")
        eye_files = {}
        if modality != "eeg":
            for f in glob.glob(os.path.join(data_dir, "eye_feature_smooth", str(session), "*.mat")):
                eye_files[subject_id(f)] = f
        for f in eeg_files:
            s = subject_id(f)
            eeg = trial_arrays(loadmat(f), feature)
            if not eeg:
                sys.exit(f"No '{feature}<n>' keys in {f} (run with --inspect)")
            eye = {}
            if modality != "eeg":
                if s not in eye_files:
                    sys.exit(f"No eye-movement file for subject {s}, session {session}")
                eye = trial_arrays(loadmat(eye_files[s]), eye_prefix)
            for t in sorted(eeg):
                a = eeg[t]                                   # (62 channels, W windows, 5 bands)
                n = a.shape[1]
                parts = [a.transpose(1, 0, 2).reshape(n, -1)]  # (W, 310)
                if modality != "eeg":
                    e = orient_eye(eye[t], n)                # (W, 31)
                    if e.shape[0] != n:
                        mismatched += 1
                        n = min(n, e.shape[0])
                    parts = [parts[0][:n], e[:n]]
                    if modality == "eye":
                        parts = parts[1:]
                X.append(np.hstack(parts))
                y += [SESSION_LABELS[session][t - 1]] * n
                subj += [s] * n
                sess += [session] * n
                trial += [t] * n
                widx += list(range(n))
    if mismatched:
        print(f"warning: {mismatched} trials had different EEG/eye window counts; truncated to the shorter")
    return {"X": np.vstack(X), "y": np.array(y), "subj": np.array(subj), "sess": np.array(sess),
            "trial": np.array(trial), "widx": np.array(widx), "class_names": np.array(SEED_CLASSES),
            "dataset": np.array("seed_iv"), "overlap": np.array(0)}  # SEED-IV windows do not overlap


def load_data(args):
    if args.features:
        with np.load(args.features) as z:
            return {k: z[k] for k in z.files}
    if args.dataset == "gameemo":
        return extract_gameemo(args.data_dir, args.gameemo_variant, args.window, args.step)
    return load_seed_iv(args.data_dir, args.modality, args.feature, args.eye_prefix)


# ----------------------------------------------------------------------------
# Evaluation protocols
# ----------------------------------------------------------------------------
def n_folds(protocol, n_subjects):
    return {"random_window": N_RANDOM_FOLDS, "pooled": 1, "within_block": n_subjects, "loso": n_subjects,
            "within": 3 * n_subjects, "loso_clip": n_subjects}[protocol]


def make_split(d, protocol, fold, seed):
    """Boolean train/test masks over windows, plus a description and the held-out subject (if any)."""
    subjects = np.unique(d["subj"])
    if protocol in ("within", "loso_clip") and str(d["dataset"]) != "seed_iv":
        sys.exit(f"--protocol {protocol} needs SEED-IV's 24 film clips per session")
    if not 0 <= fold < n_folds(protocol, len(subjects)):
        sys.exit(f"--fold must be in [0, {n_folds(protocol, len(subjects)) - 1}] for {protocol}")
    tid = d["subj"] * 1000 + d["sess"] * 100 + d["trial"]

    if protocol == "random_window":
        # The common (leaky) practice: shuffle individual windows. Overlapping neighbours of every
        # test window, from the same recording, end up in training.
        skf = StratifiedKFold(n_splits=N_RANDOM_FOLDS, shuffle=True, random_state=seed)
        _, test_idx = list(skf.split(d["X"], d["y"]))[fold]
        test = np.zeros(len(d["y"]), bool)
        test[test_idx] = True
        return ~test, test, f"random windows, fold {fold + 1}/{N_RANDOM_FOLDS}", None
    if protocol == "pooled":
        # Whole recordings held out, but every subject can appear in train AND test.
        trials, first = np.unique(tid, return_index=True)
        _, test_trials = train_test_split(trials, test_size=0.2, stratify=d["y"][first], random_state=seed)
        test = np.isin(tid, test_trials)
        return ~test, test, "all subjects pooled, 20% of recordings held out", None
    s = int(subjects[fold % len(subjects)] if protocol != "within" else subjects[fold // 3])
    if protocol == "within_block":
        # One subject; each recording is cut in time: first 70% trains, last 30% tests. Windows that
        # overlap the cut are dropped so no sample appears on both sides.
        train, test = np.zeros(len(d["y"]), bool), np.zeros(len(d["y"]), bool)
        gap = int(d["overlap"])
        for t in np.unique(tid[d["subj"] == s]):
            m = tid == t
            cut = int(round(BLOCK_TRAIN_FRAC * (d["widx"][m].max() + 1)))
            train |= m & (d["widx"] < cut)
            test |= m & (d["widx"] >= cut + gap)
        return train, test, f"subject {s}: first {BLOCK_TRAIN_FRAC:.0%} of each recording trains, rest tests", s
    if protocol == "within":
        se = fold % 3 + 1
        mask = (d["subj"] == s) & (d["sess"] == se)
        return (mask & (d["trial"] <= N_TRAIN_TRIALS), mask & (d["trial"] > N_TRAIN_TRIALS),
                f"subject {s}, session {se}: trials 1-16 train, 17-24 test", s)
    if protocol == "loso":
        return d["subj"] != s, d["subj"] == s, f"held-out subject {s}", s
    # loso_clip: neither the person nor the film clip is seen in training
    return ((d["subj"] != s) & (d["trial"] <= N_TRAIN_TRIALS),
            (d["subj"] == s) & (d["trial"] > N_TRAIN_TRIALS),
            f"held-out subject {s} and held-out clips 17-24", s)


def subject_zscore(X, subj):
    """Z-score each subject with its own statistics (uses unlabeled test-subject data)."""
    X = X.copy()
    for s in np.unique(subj):
        m = subj == s
        X[m] = (X[m] - X[m].mean(0)) / (X[m].std(0) + 1e-8)
    return X


def build_model(name, seed):
    if name == "logreg":
        return make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    if name == "svm":
        return make_pipeline(StandardScaler(), SVC(kernel="rbf", C=1.0, gamma="scale"))
    if name == "mlp":  # the original project's best configuration: PCA (99.9% variance) + MLP(100, 50)
        return make_pipeline(StandardScaler(), PCA(n_components=0.999, random_state=seed),
                             MLPClassifier(hidden_layer_sizes=(100, 50), max_iter=500, random_state=seed))
    raise ValueError(name)


def evaluate(y_true, y_pred, trial_ids, class_names):
    labels = list(range(len(class_names)))
    votes, truth = defaultdict(list), {}
    for g, yt, yp in zip(trial_ids, y_true, y_pred):
        votes[g].append(yp)
        truth[g] = yt
    trial_hits = [Counter(v).most_common(1)[0][0] == truth[g] for g, v in votes.items()]
    recalls = recall_score(y_true, y_pred, labels=labels, average=None, zero_division=0)
    return {
        "window_accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0)),
        "trial_accuracy": float(np.mean(trial_hits)),
        "per_class_recall": {c: float(r) for c, r in zip(class_names, recalls)},
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
        "n_test_trials": len(votes),
    }


# ----------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------
def run_fold(args):
    t0 = time.time()
    d = load_data(args)
    dataset, class_names = str(d["dataset"]), [str(c) for c in d["class_names"]]
    train, test, desc, held_out = make_split(d, args.protocol, args.fold, args.seed)
    X = subject_zscore(d["X"], d["subj"]) if args.subject_norm else d["X"]
    model = build_model(args.model, args.seed)
    model.fit(X[train], d["y"][train])
    pred = model.predict(X[test])
    tid = d["subj"] * 1000 + d["sess"] * 100 + d["trial"]
    metrics = evaluate(d["y"][test], pred, tid[test], class_names)

    modality = args.modality if dataset == "seed_iv" else "eeg"
    parts = [dataset, modality] + ([args.feature] if dataset == "seed_iv" and modality != "eye" else []) + [args.model]
    run_name = "_".join(parts) + ("_snorm" if args.subject_norm else "")
    out_dir = os.path.join(args.results_dir, args.protocol, run_name)
    os.makedirs(out_dir, exist_ok=True)
    record = {
        "dataset": dataset, "protocol": args.protocol, "fold": args.fold, "split": desc, "run": run_name,
        "model": args.model, "subject_norm": args.subject_norm, "test_subject": held_out,
        "n_train_windows": int(train.sum()), "n_test_windows": int(test.sum()),
        "n_features": int(X.shape[1]), "seed": args.seed,
        "runtime_seconds": round(time.time() - t0, 2), "host": socket.gethostname(),
        **metrics,
    }
    path = os.path.join(out_dir, f"fold_{args.fold:02d}.json")
    with open(path, "w") as fh:
        json.dump(record, fh, indent=2)
    print(f"[{args.protocol} fold {args.fold}] {desc} | {run_name} | "
          f"window acc {metrics['window_accuracy']:.3f}, macro-F1 {metrics['macro_f1']:.3f}, "
          f"trial acc {metrics['trial_accuracy']:.3f} | {record['runtime_seconds']}s -> {path}")


def aggregate(results_dir):
    groups = defaultdict(list)
    for path in glob.glob(os.path.join(results_dir, "*", "*", "fold_*.json")):
        with open(path) as fh:
            r = json.load(fh)
        groups[(r["protocol"], r["run"])].append(r)
    if not groups:
        sys.exit(f"No fold results under {results_dir}")
    rows = ["protocol,run,folds,window_acc_mean,window_acc_sd,macro_f1_mean,macro_f1_sd,trial_acc_mean,trial_acc_sd"]
    print(f"{'protocol':<14} {'run':<30} {'folds':>5}  {'window acc':>13}  {'macro-F1':>13}  {'trial acc':>13}")
    for (protocol, run), rs in sorted(groups.items()):
        stats = []
        for key in ("window_accuracy", "macro_f1", "trial_accuracy"):
            v = np.array([r[key] for r in rs])
            stats += [v.mean(), v.std(ddof=1) if len(v) > 1 else 0.0]
        print(f"{protocol:<14} {run:<30} {len(rs):>5}  " +
              "  ".join(f"{stats[i]:.3f} ± {stats[i + 1]:.3f}" for i in (0, 2, 4)))
        rows.append(",".join([protocol, run, str(len(rs))] + [f"{x:.4f}" for x in stats]))
    with open(os.path.join(results_dir, "summary.csv"), "w") as fh:
        fh.write("\n".join(rows) + "\n")
    print(f"wrote {os.path.join(results_dir, 'summary.csv')}")


def inspect(args):
    if args.dataset == "gameemo":
        files = find_gameemo_files(args.data_dir, args.gameemo_variant)
        subjects = sorted({s for s, _ in files})
        print(f"{len(files)} recordings, subjects {subjects}")
        for key in sorted(files):
            sig, path = read_recording(files[key], 1)
            if sig is not None and key == min(files):
                print(f"  {path}: {sig.shape[0]} samples ({sig.shape[0] / GAMEEMO_FS:.1f} s) x {sig.shape[1]} channels")
        return
    for folder in ("eeg_feature_smooth", "eye_feature_smooth"):
        for session in (1, 2, 3):
            files = sorted(glob.glob(os.path.join(args.data_dir, folder, str(session), "*.mat")))
            print(f"{folder}/{session}: {len(files)} files, subjects {sorted(subject_id(f) for f in files)}")
            if files and session == 1:
                mat = loadmat(files[0])
                keys = sorted(k for k in mat if not k.startswith("__"))
                print(f"  {os.path.basename(files[0])}: {len(keys)} keys, e.g. {keys[:6]}")
                for k in keys[:2]:
                    print(f"  {k}: shape {np.asarray(mat[k]).shape}")


def make_synthetic_gameemo(out_dir, n_subjects=6, seconds=60, seed=0):
    """Write small GAMEEMO-shaped CSVs: noise plus class- and subject-specific band power."""
    if os.path.isdir(out_dir) and any(f.endswith(".csv") for _, _, fs in os.walk(out_dir) for f in fs):
        return
    rng = np.random.default_rng(seed)
    t = np.arange(seconds * GAMEEMO_FS) / GAMEEMO_FS
    freqs = [2, 6, 10, 20, 40]  # one tone per band
    shared = rng.uniform(0.5, 1.5, size=(4, len(freqs), 14))
    for s in range(1, n_subjects + 1):
        own = rng.uniform(0.5, 1.5, size=(4, len(freqs), 14))
        gain = rng.uniform(0.5, 2.0, size=14)  # subject-specific electrode contact
        folder = os.path.join(out_dir, f"(S{s:02d})", "Preprocessed EEG Data", ".csv format")
        os.makedirs(folder, exist_ok=True)
        for g in range(1, 5):
            amp = 0.5 * shared[g - 1] + 0.5 * own[g - 1]                      # (bands, channels)
            sig = sum(amp[b] * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.3))[:, None]
                      for b, f in enumerate(freqs))
            sig = gain * (sig + rng.normal(scale=2.0, size=(len(t), 14)))
            header = ",".join(GAMEEMO_CHANNELS)
            np.savetxt(os.path.join(folder, f"S{s:02d}G{g}AllChannels.csv"), sig, delimiter=",",
                       header=header, comments="", fmt="%.4f")
    print(f"wrote synthetic GAMEEMO-shaped data to {out_dir}")


def make_synthetic_seed(out_dir, n_subjects=15, seed=0):
    """Write small SEED-IV-shaped feature files with a weak class signal plus subject offsets."""
    if glob.glob(os.path.join(out_dir, "eeg_feature_smooth", "1", "*.mat")):
        return
    rng = np.random.default_rng(seed)
    eeg_shared, eye_shared = rng.normal(size=(4, 62, 5)), rng.normal(size=(4, 31))
    for s in range(1, n_subjects + 1):
        eeg_own, eye_own = rng.normal(size=(4, 62, 5)), rng.normal(size=(4, 31))
        eeg_offset, eye_offset = rng.normal(scale=1.5, size=(62, 5)), rng.normal(scale=1.5, size=31)
        for session in (1, 2, 3):
            eeg_mat, eye_mat = {}, {}
            for t in range(1, 25):
                c, w = SESSION_LABELS[session][t - 1], int(rng.integers(8, 15))
                trial_noise = rng.normal(scale=0.5, size=(62, 5))
                eeg = (0.06 * eeg_shared[c] + 0.12 * eeg_own[c] + eeg_offset + trial_noise
                       + rng.normal(size=(w, 62, 5)))
                eye = 0.25 * eye_shared[c] + 0.25 * eye_own[c] + eye_offset + rng.normal(size=(w, 31))
                eeg_mat[f"de_LDS{t}"] = eeg.transpose(1, 0, 2)
                eye_mat[f"eye_{t}"] = eye.T
            for folder, mat in (("eeg_feature_smooth", eeg_mat), ("eye_feature_smooth", eye_mat)):
                path = os.path.join(out_dir, folder, str(session))
                os.makedirs(path, exist_ok=True)
                savemat(os.path.join(path, f"{s}_2016010{session}.mat"), mat)
    print(f"wrote synthetic SEED-IV-shaped data to {out_dir}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset", choices=("gameemo", "seed_iv"), default="gameemo")
    p.add_argument("--data-dir", help="raw dataset folder (default /data/gameemo or /data/SEED_IV)")
    p.add_argument("--features", help="precomputed feature .npz written by --extract (skips raw loading)")
    p.add_argument("--extract", metavar="NPZ", help="compute features, save them to NPZ and exit")
    p.add_argument("--results-dir", default="results")
    p.add_argument("--protocol", choices=PROTOCOLS, default="loso")
    p.add_argument("--fold", type=int, default=0, help="fold index (one pod per fold)")
    p.add_argument("--model", choices=("logreg", "svm", "mlp"), default="logreg")
    p.add_argument("--subject-norm", action="store_true", help="z-score each subject with its own statistics")
    p.add_argument("--seed", type=int, default=42)
    g = p.add_argument_group("GAMEEMO")
    g.add_argument("--gameemo-variant", choices=("preprocessed", "raw"), default="preprocessed")
    g.add_argument("--window", type=float, default=4.0, help="window length in seconds")
    g.add_argument("--step", type=float, default=2.0, help="step between window starts in seconds")
    g = p.add_argument_group("SEED-IV")
    g.add_argument("--modality", choices=("eeg", "eye", "fusion"), default="eeg")
    g.add_argument("--feature", default="de_LDS", help="EEG key prefix: de_LDS, de_movingAve, psd_LDS, psd_movingAve")
    g.add_argument("--eye-prefix", default="eye_", help="eye-movement key prefix in the .mat files")
    p.add_argument("--inspect", action="store_true", help="print the dataset layout and exit")
    p.add_argument("--aggregate", action="store_true", help="summarize fold results and exit")
    p.add_argument("--synthetic", metavar="DIR", help="generate synthetic data for --dataset in DIR and use it")
    args = p.parse_args()

    if args.aggregate:
        return aggregate(args.results_dir)
    if args.synthetic:
        (make_synthetic_gameemo if args.dataset == "gameemo" else make_synthetic_seed)(args.synthetic)
        args.data_dir = args.synthetic
    if args.data_dir is None:
        args.data_dir = "/data/gameemo" if args.dataset == "gameemo" else "/data/SEED_IV"
    if args.inspect:
        return inspect(args)
    if args.extract:
        d = load_data(args)
        os.makedirs(os.path.dirname(os.path.abspath(args.extract)), exist_ok=True)
        np.savez_compressed(args.extract, **d)
        return print(f"wrote {args.extract} ({d['X'].shape[0]} windows x {d['X'].shape[1]} features)")
    run_fold(args)


if __name__ == "__main__":
    main()
