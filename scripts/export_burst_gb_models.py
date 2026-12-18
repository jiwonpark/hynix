#!/usr/bin/env python3
"""Train & export exact 1-per-coin HistGradientBoostingClassifier models for `sz_r48_gb_percoin_cv`.

Exports two model sets to `backend/burst_gb_models.json` (pure JSON trees, ZERO sklearn required at runtime):
  - `live_2027`: trained on ALL 5 years (2022–2026, strictly causal for live trading after 2026-12-16)
  - `fold_2026`: trained on 2022–2025 only (7-day purge before 2026, strictly OOS for 2026 replay bars)

Verifies exact bit-level (< 1e-12) parity between the exported JSON forest evaluator and
scikit-learn's `predict_proba` for every exported model, and writes golden verification vectors.
Automatically deletes the regenerated temporary `dataset.npz` afterwards.
"""
import gc
import json
import subprocess
import sys
import time
import warnings
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
NN_DIR = ROOT / "research" / "swing-surge-nn-2026-12-18"
OUT_PATH = ROOT / "backend" / "burst_gb_models.json"
PURGE_MIN = 7 * 1440  # 7-day purge gap
COINS_ALL = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
TRADED = ["BTC", "ETH", "SOL", "BNB", "DOGE"]
SYMBOLS = {c: f"{c}USDT" for c in TRADED}
CUTOFF_2026_END_ISO = "2026-12-16T00:00:00Z"  # 2026-12-09 + 7d purge


def fit_histgb(X_tr: np.ndarray, y_tr: np.ndarray):
    sc = StandardScaler()
    Xtr = np.clip(sc.fit_transform(X_tr), -5.0, 5.0)
    clf = HistGradientBoostingClassifier(
        max_iter=200,
        max_depth=4,
        learning_rate=0.03,
        min_samples_leaf=100,
        l2_regularization=10.0,
        early_stopping=True,
        validation_fraction=0.15,
        n_iter_no_change=15,
        random_state=42,
    )
    clf.fit(Xtr, y_tr)
    return sc, clf


def serialize_model(sc: StandardScaler, clf: HistGradientBoostingClassifier, meta: dict) -> dict:
    trees = []
    for step in clf._predictors:
        nodes = step[0].nodes
        # Compact node encoding:
        #   leaf:     [val] (length 1)
        #   internal: [feat_idx, num_threshold, left, right, missing_go_to_left] (length 5)
        t_nodes = []
        for nd in nodes:
            if nd["is_leaf"]:
                t_nodes.append([float(nd["value"])])
            else:
                assert not nd["is_categorical"], "Categorical splits not supported"
                t_nodes.append([
                    int(nd["feature_idx"]),
                    float(nd["num_threshold"]),
                    int(nd["left"]),
                    int(nd["right"]),
                    int(nd["missing_go_to_left"]),
                ])
        trees.append(t_nodes)
    return {
        "meta": meta,
        "mean": [float(v) for v in sc.mean_],
        "scale": [float(v) for v in sc.scale_],
        "baseline": float(np.asarray(clf._baseline_prediction).ravel()[0]),
        "n_trees": len(trees),
        "trees": trees,
    }


def eval_serialized(model: dict, X: np.ndarray) -> np.ndarray:
    mean = np.asarray(model["mean"], dtype=np.float64)
    scale = np.asarray(model["scale"], dtype=np.float64)
    Xs = np.clip((X - mean) / scale, -5.0, 5.0)
    raw = np.full(len(Xs), float(model["baseline"]), dtype=np.float64)
    trees = model["trees"]
    for i in range(len(Xs)):
        row = Xs[i]
        acc = raw[i]
        for nodes in trees:
            idx = 0
            while True:
                nd = nodes[idx]
                if len(nd) == 1:
                    acc += nd[0]
                    break
                v = row[nd[0]]
                if np.isnan(v):
                    idx = nd[2] if nd[4] else nd[3]
                elif v <= nd[1]:
                    idx = nd[2]
                else:
                    idx = nd[3]
        raw[i] = acc
    return 1.0 / (1.0 + np.exp(-raw))


def main():
    t0 = time.time()
    ds_path = NN_DIR / "dataset.npz"
    created_ds = False
    if not ds_path.exists():
        print("Regenerating research/swing-surge-nn-2026-12-18/dataset.npz...", flush=True)
        subprocess.run([sys.executable, "-Bu", str(NN_DIR / "build_features.py")], check=True)
        created_ds = True

    fnames = json.loads((NN_DIR / "fnames.json").read_text(encoding="utf-8"))
    d = dict(np.load(ds_path))
    w_order = ["oos22", "older", "middle", "recent"]
    la = lambda sfx: np.concatenate([d[f"{w}__{sfx}"] for w in w_order], axis=0)
    Xa = la("Xa").astype(np.float64)
    ya_r48 = la("ya_r48").astype(np.int64)
    ja_c = la("ja_c").astype(np.int64)
    abs_a = la("abs_a").astype(np.int64)
    wa = np.concatenate([np.full(len(d[f"{w}__Xa"]), wi, dtype=np.int8) for wi, w in enumerate(w_order)])
    del d
    gc.collect()

    te_2026 = wa == 3
    te_lo_26 = int(abs_a[te_2026].min())
    max_abs = int(abs_a.max())
    print(f"Loaded Xa={Xa.shape}, fnames={len(fnames)}, te_lo_26={te_lo_26}, max_abs={max_abs}", flush=True)

    payload = {
        "schema_version": 1,
        "strategy_id": "sz_r48_gb_percoin_cv",
        "exported_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "live_cutoff_utc": CUTOFF_2026_END_ISO,
        "live_cutoff_epoch_s": 1797379200,  # 2026-12-16T00:00:00Z
        "coins_all": COINS_ALL,
        "traded_symbols": [SYMBOLS[c] for c in TRADED],
        "fnames": fnames,
        "n_dir": 41,
        "clip_range": [-5.0, 5.0],
        "models": {"live_2027": {}, "fold_2026": {}},
        "golden": {},
    }

    for coin in TRADED:
        j = COINS_ALL.index(coin)
        sym = SYMBOLS[coin]
        valid_j = (ja_c == j) & (ya_r48 >= 0)

        # 1. fold_2026: train 2022–2025 with 7d purge before 2026
        tr_26 = valid_j & (abs_a < te_lo_26 - PURGE_MIN)
        te_26 = valid_j & te_2026
        sc26, clf26 = fit_histgb(Xa[tr_26], ya_r48[tr_26])
        p_ref_26 = clf26.predict_proba(np.clip(sc26.transform(Xa[te_26]), -5.0, 5.0))[:, 1]
        auc_26 = float(roc_auc_score(ya_r48[te_26], p_ref_26))
        m26 = serialize_model(sc26, clf26, {
            "train_range": "2022-01-01..2025-12-07",
            "purge_days": 7,
            "n_train": int(tr_26.sum()),
            "pos_rate": round(float(ya_r48[tr_26].mean()), 6),
            "oos_2026_auc": round(auc_26, 6),
            "oos_2026_n": int(te_26.sum()),
        })
        p_ser_26 = eval_serialized(m26, Xa[te_26])
        diff_26 = float(np.max(np.abs(p_ser_26 - p_ref_26)))
        assert diff_26 < 1e-12, f"{sym} fold_2026 parity failed: {diff_26}"
        payload["models"]["fold_2026"][sym] = m26

        # 2. live_2027: train on ALL 5 years (2022–2026)
        sc_all, clf_all = fit_histgb(Xa[valid_j], ya_r48[valid_j])
        X_chk = Xa[te_26][:200]
        p_ref_all = clf_all.predict_proba(np.clip(sc_all.transform(X_chk), -5.0, 5.0))[:, 1]
        m_all = serialize_model(sc_all, clf_all, {
            "train_range": "2022-01-01..2026-12-09",
            "purge_days_after": 7,
            "n_train": int(valid_j.sum()),
            "pos_rate": round(float(ya_r48[valid_j].mean()), 6),
        })
        p_ser_all = eval_serialized(m_all, X_chk)
        diff_all = float(np.max(np.abs(p_ser_all - p_ref_all)))
        assert diff_all < 1e-12, f"{sym} live_2027 parity failed: {diff_all}"
        payload["models"]["live_2027"][sym] = m_all

        # Golden check rows (first 3 rows of 2026)
        payload["golden"][sym] = {
            "X": [[float(v) for v in Xa[te_26][k]] for k in range(3)],
            "p_fold_2026": [float(p_ref_26[k]) for k in range(3)],
            "p_live_2027": [float(p_ref_all[k]) for k in range(3)],
        }
        print(
            f"  {sym:8s}: fold_2026 n={m26['meta']['n_train']:4d} trees={m26['n_trees']:3d} "
            f"auc26={auc_26:.4f} diff={diff_26:.2e} | live_2027 n={m_all['meta']['n_train']:4d} "
            f"trees={m_all['n_trees']:3d} diff={diff_all:.2e}",
            flush=True,
        )

    # Confirm 2026-12-16T00:00:00Z epoch
    import calendar
    payload["live_cutoff_epoch_s"] = int(calendar.timegm((2026, 12, 16, 0, 0, 0, 0, 0, 0)))

    OUT_PATH.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    sz = OUT_PATH.stat().st_size
    print(f"Wrote {OUT_PATH} ({sz:,} bytes) in {time.time()-t0:.1f}s", flush=True)

    if created_ds and ds_path.exists():
        ds_path.unlink()
        print("Cleaned up temporary dataset.npz", flush=True)


if __name__ == "__main__":
    main()
