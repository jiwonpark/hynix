"""Export the 2026 forward trees and three-seed nets, and compare to the frozen forecasts."""

import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np
from export_burst_gb_models import COINS_ALL, ROOT, fit_histgb, serialize_model
from sklearn.neural_network import MLPClassifier

sys.path.insert(0, str(ROOT))
from backend.burst_hold_models import predict


def main(folder):
    root = folder / "burst-forward-audit"
    samples = [
        dict(np.load(root / name))
        for name in ("oos22.npz", "market-older.npz", "market-middle.npz", "market-recent.npz")
    ]
    start = int(samples[-1]["first"])
    dates = np.concatenate([s["m"] + int(s["first"]) for s in samples])
    X, y, markets = (np.concatenate([s[key] for s in samples]) for key in ("features", "y", "j"))
    train = (dates < start - 7 * 1440) & (y >= 0)
    ref = np.load(root / "forecasts-recent.npz")["fit"]
    models = {}
    for j, coin in enumerate(COINS_ALL):
        use = train & (markets == j)
        sc, tree = fit_histgb(X[use], y[use])
        model = serialize_model(sc, tree, {"last_label_s": int(dates[use].max() + 2880) * 60})
        Z = np.clip(sc.transform(X[use]), -5, 5)
        model["nets"] = []
        for seed in (7, 42, 99):
            net = MLPClassifier(
                hidden_layer_sizes=(64, 32),
                activation="relu",
                alpha=1.0,
                batch_size=256,
                learning_rate_init=0.001,
                max_iter=60,
                early_stopping=True,
                validation_fraction=0.15,
                n_iter_no_change=8,
                random_state=seed,
            ).fit(Z, y[use])
            model["nets"].append([[w.tolist(), b.tolist()] for w, b in zip(net.coefs_, net.intercepts_)])
        test = samples[-1]["j"] == j
        p = predict(model, samples[-1]["features"][test])
        error = np.max(abs(p - ref[test, :2]), axis=0)
        print(coin, test.sum(), error, flush=True)
        np.testing.assert_allclose(p, ref[test, :2], atol=2e-6, rtol=0)
        models[coin + "USDT"] = model
    blob = json.dumps({"first_s": start * 60, "models": models}, allow_nan=False, separators=(",", ":"))
    (ROOT / "backend" / "burst_hold_models.json.gz").write_bytes(gzip.compress(blob.encode(), mtime=0))


if __name__ == "__main__":
    main(Path(os.environ["STUDIES"]))
