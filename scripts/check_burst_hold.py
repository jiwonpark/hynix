"""Reproduce research signals and retention rights independently of execution."""

import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import burst_hold as hold
from backend.burst_hold_build import swing_features
from backend.burst_hold_inventory import inventory


def verify(root):
    def load(name):
        with np.load(root / (name + ".npz")) as f:
            return dict(f)

    d = load("swing-trend-carry/display")
    x = load("swing-stranded-flow/recent")
    h = d["recent0_t"]
    p = x["price"]
    f = x["funding"]
    flow = x["flow"]
    original = load("swing-reflected-inventory/data-recent")
    X, y = inventory(p, flow, f, h)
    np.testing.assert_allclose(X, original["X"], atol=1.0e-7)
    np.testing.assert_array_equal(y[:-72], original["Y"][:, :, 3])
    print("Inventory features and realized training labels match", flush=True)
    frame = swing_features(p, flow, f, h)
    q = x["tape"][h[:-1] + 1]
    prices = np.divide(q[:, :, 2:], q[:, :, :2], out=np.zeros_like(q[:, :, 2:]), where=q[:, :, :2] > 0)
    pred = load("swing-reflected-inventory/pred-recent")
    inv = np.pad(pred["logits"][:, :, 3], ((192, 0), (0, 0)))
    frame.update(
        price=p[h[0] :],
        funding=f[h[0] :],
        quotes=prices,
        inventory=inv,
        close_s=(int(x["start"]) + h * 5) * 60,
    )
    cfg = hold.config()
    fast, slow = hold.channel_values(frame, cfg)
    np.testing.assert_array_equal(fast, d["recent0_early"])
    slow0 = d["recent0_slow"]
    ix = np.arange(len(h)) + 1
    a = hold.cs(slow0.astype(float))
    np.testing.assert_array_equal(slow, -np.sign(a[ix] - a[(ix - 96).clip(min=0)]))
    ref = load("burst-forward-audit/market-recent")
    votes = np.pad(ref["entry_signals"], ((1, 0), (0, 0)))
    conf = np.ones((*votes.shape, 2))
    conf[ref["i"] + 1, ref["j"]] = load("burst-forward-audit/forecasts-recent")["forward_reference"][:, :2]
    vol = np.pad(ref["vol"], ((1, 0), (0, 0)))
    frame.update(
        r4=votes,
        z4=votes * 3,
        qr4_raw=np.full(votes.shape, 3.0),
        room_sgn=votes,
        prob=conf,
        r1_l=np.pad(ref["risk"][:, :, 0], ((1, 0), (0, 0))),
        r1_s=np.pad(ref["risk"][:, :, 1], ((1, 0), (0, 0))),
        v1=vol,
        va5=np.maximum(0.15, np.sqrt(8760) * vol[:, [0, 1, 2, 4, 5]]).mean(1),
    )
    actual = hold.decide(frame, cfg, 360)
    np.testing.assert_array_equal(actual["signals"], d["recent0_baseline"])
    np.testing.assert_allclose(actual["base"], d["recent0_weights"], atol=1.0e-10)
    duration = (actual["end"] - np.arange(len(h))[:, None] * 12).clip(0, 12)
    np.testing.assert_array_equal(duration[:-1], d["recent0_duration"][:-1])
    rights = load("swing-release-auction/rights-0-recent")
    allowed = rights["grant"][rights["names"].tolist().index("hold_pool")]
    mask = actual["keep"][:, :, 0] + 2 * actual["keep"][:, :, 1]
    np.testing.assert_array_equal(mask, allowed)
    print(
        votes.size,
        "hourly cells verified.",
        np.count_nonzero(votes),
        "signals.",
        np.count_nonzero(mask),
        "hold permissions.",
    )


if __name__ == "__main__":
    verify(Path(os.environ["STUDIES"]))
