# SETUP: running the project step by step

This guide runs the full pipeline on any machine with Python 3.11. For the Nautilus (Kubernetes) version that produced the reported results, see [CLOUDSETUP.md](CLOUDSETUP.md).

## 1. Get the code

```bash
git clone https://gitlab.nrp-nautilus.io/bxnwx2/eeg-emotion-nautilus.git
cd eeg-emotion-nautilus
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Or use the container image that GitLab CI builds from the `Dockerfile`:

```bash
docker run --rm -it gitlab-registry.nrp-nautilus.io/bxnwx2/eeg-emotion-nautilus:latest bash
```

## 2. Check the install on synthetic data (about 30 s, no download)

```bash
python main.py --synthetic /tmp/synth --extract /tmp/synth.npz
python main.py --features /tmp/synth.npz --protocol loso --fold 0 --model svm --results-dir /tmp/results
python main.py --aggregate --results-dir /tmp/results
```

The synthetic generator writes 6 fake subjects × 4 games of GAMEEMO-shaped CSVs, so this exercises every step: CSV loading, band-pass filtering, differential-entropy features, splitting, training and scoring.

## 3. Download GAMEEMO

GAMEEMO (Alakus, Gonen & Turkoglu, 2020) is on Kaggle. Its license is "copyright-authors", so the data is **not** in this repository and must not be committed.

```bash
pip install kaggle                       # needs ~/.kaggle/kaggle.json (chmod 600), never commit it
kaggle datasets download -d wajahat1064/emotion-recognition-using-eeg-and-computer-games -p gameemo --unzip
```

Any folder layout works: the loader searches recursively for `S01G1AllChannels.csv` … `S28G4AllChannels.csv` (the preprocessed CSVs; `--gameemo-variant raw` uses `S01G1AllRawChannels.csv` instead). Check what it finds:

```bash
python main.py --dataset gameemo --data-dir gameemo --inspect
```

Expected: 112 recordings from 28 subjects (in the Kaggle copy, S26 has no usable 14-channel data, so extraction keeps 108 recordings from 27 subjects), about 38,252 samples (≈ 299 s) × 14 channels each.

## 4. Extract features (once, about 1 minute)

```bash
python main.py --dataset gameemo --data-dir gameemo --extract data/gameemo_de.npz
```

For every recording, each of the 14 channels is band-pass filtered into delta (1–4 Hz), theta (4–8), alpha (8–14), beta (14–31) and gamma (31–50), then cut into 4 s windows every 2 s. Each window gets a differential-entropy value per channel and band, so the output is about 16,600 windows × 70 features. The `.npz` is git-ignored.

## 5. Run experiments

One call trains and scores one fold:

```bash
python main.py --features data/gameemo_de.npz --protocol loso --fold 0 --model svm
```

| `--protocol` | Train on | Test on | Folds |
|---|---|---|---|
| `random_window` | 80% of all windows, shuffled | the other 20% | 5 |
| `pooled` | 80% of recordings, all subjects mixed | remaining 20% of recordings | 1 |
| `within_block` | one subject, first 70% of each recording | same subject, last 30% (overlapping windows dropped) | 27 |
| `loso` | 26 subjects | the held-out subject | 27 |

Models: `--model logreg | svm | mlp`. Add `--subject-norm` to z-score every subject with its own (unlabeled) statistics.

To run everything that pod *i* of the Kubernetes Job runs, use the same script:

```bash
FEATURES=data/gameemo_de.npz RESULTS=results sh scripts/run_index.sh 0
for i in $(seq 0 27); do FEATURES=data/gameemo_de.npz RESULTS=results sh scripts/run_index.sh $i; done   # everything, ~1-2 h on one CPU
```

## 6. Summarize and plot

```bash
python main.py --aggregate --results-dir results          # prints a table, writes results/summary.csv
python scripts/make_figures.py --results-dir results --out-dir reports
```

`reports/` gets `figures/*.pdf|png`, `results_table.tex` (included by the report) and `summary_long.csv`.

## 7. Build the report

The LaTeX source is in `report/`. Upload the folder to Overleaf (or run `latexmk -pdf main.tex` inside it). It reads figures and the table from `../reports/`.

## SEED-IV (optional, needs a license from BCMI)

The SEED-IV loader from the original proposal is still included. With the data at `/data/SEED_IV`:

```bash
python main.py --dataset seed_iv --data-dir /data/SEED_IV --inspect
python main.py --dataset seed_iv --data-dir /data/SEED_IV --protocol loso --fold 0 --model mlp --modality fusion
```

SEED-IV adds the `within` (trials 1–16 vs 17–24) and `loso_clip` protocols and eye-movement fusion.
