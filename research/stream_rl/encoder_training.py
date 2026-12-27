"""Delayed SGD through a private copy of each ETH forecasting encoder."""

from __future__ import annotations

import ctypes as ct
import math

if __package__:
    from .large_moves import NEITHER, UP, learn, logistic
    from .multiscale import WIDTH, Encoded, inputs
    from .sequence import Network
    from .stages import MODELS, predict, separate, update
else:
    from large_moves import NEITHER, UP, learn, logistic
    from multiscale import WIDTH, Encoded, inputs
    from sequence import Network
    from stages import MODELS, predict, separate, update

RATE = 0.0005
PAIRS = tuple(k for name in MODELS for k in (name, "adaptive_" + name))


def architecture(key):
    return key.split("_")[-1]


def predict_head(key, weights, x):
    return predict(weights, x) if key.startswith("split_") else logistic(weights, x)


def hidden_gradient(key, weights, x, params, outcome):
    """d(cross entropy)/d(hidden), including the clipped standardization."""
    p = predict_head(key, weights, x)
    if key.startswith("split_"):
        move, up = separate(p)
        terms = [(move - (outcome != NEITHER), weights["move"])]
        if outcome != NEITHER:
            terms.append((up - (outcome == UP), weights["direction"]))
    else:
        terms = [(p[i] - (outcome == i), row) for i, row in enumerate(weights)]
    return Encoded(
        *(
            sum(error * row[i + 1] for error, row in terms) / params["scale"][i]
            if abs(x[i + 1]) < 6.0
            else 0.0
            for i in range(WIDTH)
        )
    )


class TrainableEncoders:
    """Share across time horizons only. Never share writes with another model."""

    def __init__(self, lib, frozen, saved):
        self.initial = frozen.models
        self.forward = frozen.forward
        ptr = ct.POINTER(ct.c_double)
        lib.encoder_gradient.argtypes = [ct.c_int, ptr, ptr, ptr, ct.c_int, ptr]
        lib.encoder_gradient.restype = ct.c_int
        self.step = lib.encoder_step
        self.step.argtypes = [ct.c_int, ptr, ptr, ptr, ct.c_int, ct.c_double, ptr, ptr]
        self.step.restype = ct.c_double
        self.models = {}
        self.stats = {}
        for key in MODELS:
            name = architecture(key)
            origin = self.initial[name]
            state = saved[key] if saved is not None else None
            self.models[key] = Network(lib, name, state["weights"] if state else origin.checkpoint())
            self.stats[key] = (
                dict(state["stats"]) if state else dict(steps=0, distance=0.0, last_step=None)
            )

    def checkpoint(self):
        return {k: dict(weights=m.checkpoint(), stats=self.stats[k]) for k, m in self.models.items()}

    def encode(self, key, window, context):
        m = self.models[key]
        out = Encoded()
        if self.forward(m.kind, m.weights, window, out, WIDTH) != WIDTH:
            raise ValueError("invalid encoder width")
        return (*out, *context)

    def train(self, key, weights, params, window, context, outcome):
        # Recompute both gradients at current parameters on the saved input.
        # Never use the outcome-time order book as an input to training.
        x = inputs(self.encode(key, window, context), params)
        dh = hidden_gradient(key, weights, x, params, outcome)
        m = self.models[key]
        distance = ct.c_double()
        size = self.step(
            m.kind,
            m.weights,
            window,
            dh,
            WIDTH,
            RATE,
            self.initial[architecture(key)].weights,
            ct.byref(distance),
        )
        if not 0 <= size <= RATE + 1e-12 or not math.isfinite(distance.value):
            raise ValueError("nonfinite encoder update")
        if key.startswith("split_"):
            update(weights, x, outcome)
        else:
            learn(weights, x, outcome, 0.025 / max(1.0, sum(v * v for v in x)))
        report = self.stats[key]
        report.update(steps=report["steps"] + 1, distance=distance.value, last_step=size)
