"""Inference for the Burst Hold reference classifiers. No sklearn at runtime."""

import gzip
import json
from pathlib import Path

import numpy as np

from .burst_gb_strategy import ALL_SYMBOLS


def predict(model, features):
    # The trainer's float32 StandardScaler rounds subtraction and division separately.
    z = np.array(features, dtype="f4", copy=True)
    z -= np.asarray(model["mean"])
    z /= np.asarray(model["scale"])
    np.clip(z, -5, 5, out=z)
    if not np.isfinite(z).all():
        raise ValueError("Invalid classifier input")
    tree = np.full(len(z), model["baseline"], dtype="d")
    for nodes in model["trees"]:

        def walk(index, rows, nodes=nodes):
            node = nodes[index]
            if len(node) == 1:
                tree[rows] += node[0]
                return
            col, cut, left, right, _ = node
            mask = z[rows, col].astype("d") <= cut
            walk(left, rows[mask])
            walk(right, rows[~mask])

        walk(0, np.arange(len(z)))
    neural = np.zeros(len(z))
    for network in model["nets"]:
        layer = z
        for k, (w, bias) in enumerate(network):
            layer = layer @ np.asarray(w, dtype="f4") + np.asarray(bias, dtype="f4")
            if k < len(network) - 1:
                np.maximum(layer, 0, out=layer)
        neural += 1 / (1 + np.exp(-layer[:, 0])) / len(model["nets"])
    return np.column_stack((1 / (1 + np.exp(-tree)), neural))


def classify(features):
    with gzip.open(Path(__file__).with_name("burst_hold_models.json.gz")) as fp:
        bundle = json.load(fp)
    if features["close_s"][0] < bundle["first_s"]:
        raise ValueError("Hold classifier would use future training data")
    direction = np.sign(features["r4"])
    p = np.zeros((*direction.shape, 2))
    for j, symbol in enumerate(ALL_SYMBOLS):
        rows = np.column_stack((features["X_dir"][:, j] * direction[:, j, None], features["X_und"][:, j]))
        p[:, j] = predict(bundle["models"][symbol], rows)
    return p
