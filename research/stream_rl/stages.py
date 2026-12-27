"""Two binary probabilities for each pretrained ETH encoder and forecast horizon."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

if __package__:
    from .large_moves import NEITHER, UP
    from .sequence import NETWORKS
else:
    from large_moves import NEITHER, UP
    from sequence import NETWORKS

STAGES = ("move", "direction")
MODELS = tuple(name for k in NETWORKS for name in (k, "split_" + k))


def load_stages(base, path=Path(__file__).with_name("stage_models.json")):
    obj = json.loads(path.read_text())
    body = {k: v for k, v in obj.items() if k not in ("id", "heldout")}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if obj["id"] != digest or obj["version"] != 1 or obj["base"] != base["id"]:
        raise ValueError("two-stage model does not match five-horizon inputs")
    for h, params in base["stats"].items():
        for k in NETWORKS:
            width = len(params["models"][k]["mean"]) + 1
            for stage in STAGES:
                row = obj["stats"][h][k][stage]
                if len(row) != width or not all(map(math.isfinite, row)):
                    raise ValueError("bad binary readout")
    return obj


def chance(row, x):
    z = sum(w * v for w, v in zip(row, x))
    return 1 / (1 + math.exp(-max(-35.0, min(35.0, z))))


def predict(model, x):
    move, up = (chance(model[stage], x) for stage in STAGES)
    return (move * up, move * (1 - up), 1 - move)


def separate(p):
    move = p[0] + p[1]
    return move, p[0] / move if move else 0.5


def update(model, x, y):
    rate = 0.025 / max(1.0, sum(v * v for v in x))
    targets = {"move": y != NEITHER}
    if y != NEITHER:
        targets["direction"] = y == UP
    for stage, label in targets.items():
        row = model[stage]
        delta = rate * (label - chance(row, x))
        for i, v in enumerate(x):
            row[i] += delta * v


def auc(pairs):
    """Mann–Whitney comparison with half credit for ties."""
    pos = [p for p, y in pairs if y]
    neg = [p for p, y in pairs if not y]
    if not pos or not neg:
        return None
    return sum((p > q) + 0.5 * (p == q) for p in pos for q in neg) / (len(pos) * len(neg))
