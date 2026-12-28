"""Independent five-horizon ETH spot experiment. No exchange or order credentials."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from collections import deque
from pathlib import Path

if __package__:
    from .encoder_training import PAIRS, RATE, TrainableEncoders, architecture, predict_head
    from .large_moves import conditional_means, grade, learn, logistic, result
    from .multiscale import HORIZONS, LOOKBACKS, Context, Encoders, inputs
    from .paper import (
        FEE_BP,
        HISTORY,
        LATENCY_MS,
        SIZE,
        Step,
        Wallet,
        record_signal,
        vwap,
    )
    from .sequence import NETWORKS, STEPS, Events
    from .stages import MODELS, NEITHER, UP, auc, predict, separate, update
else:
    from encoder_training import PAIRS, RATE, TrainableEncoders, architecture, predict_head
    from large_moves import conditional_means, grade, learn, logistic, result
    from multiscale import HORIZONS, LOOKBACKS, Context, Encoders, inputs
    from paper import (
        FEE_BP,
        HISTORY,
        LATENCY_MS,
        SIZE,
        Step,
        Wallet,
        record_signal,
        vwap,
    )
    from sequence import NETWORKS, STEPS, Events
    from stages import MODELS, NEITHER, UP, auc, predict, separate, update

ARMS = {f"{k}_{h}": (k, h) for h in HORIZONS for k in NETWORKS}
MATCHED = {f"{k}_{h}": (k, h) for h in HORIZONS for k in MODELS}
TUNING = {f"{k}_{h}": (k, h) for h in HORIZONS for k in PAIRS}
MAX_DELAY = 1000


def load_bundle(base, path=Path(__file__).with_name("five_models.json")):
    bundle = json.loads(path.read_text())
    payload = {k: v for k, v in bundle.items() if k not in ("id", "heldout")}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    if (
        bundle["version"] != 1
        or digest != bundle["id"]
        or bundle["base"] != base["id"]
        or bundle["size"] != SIZE
        or bundle["fee_bp"] != FEE_BP
        or bundle["latency_ms"] != LATENCY_MS
        or set(bundle["stats"]) != {str(h) for h in HORIZONS}
        or tuple(bundle["lookbacks"]) != LOOKBACKS
        or bundle["stride_s"] != 10
    ):
        raise ValueError("incompatible five-horizon bundle")
    return bundle


def expected(means, probs):
    return sum(v * p for v, p in zip(means, probs))


class Readout:
    def __init__(self, seconds, params, saved, stages=None):
        self.staged = stages is not None
        self.seconds = seconds
        self.params = params
        self._auc = {}
        self.data = saved or dict(
            weights=deepcopy(stages)
            if self.staged
            else {k: [row[:] for row in p["weights"]] for k, p in params["models"].items()},
            updates=[0, 0, 0],
            checks=[0, 0, 0],
            totals=[0.0, 0.0, 0.0],
            until=0,
            last=None,
            dropped=0,
            interrupted=0,
            interrupted_checks=0,
            scores={
                k: dict(brier=0.0, calls=0, hits=0, buys=0, wins=0, continuous=0.0)
                for k in (MODELS if self.staged else (*NETWORKS, "frequency"))
            },
        )
        self.data["dropped"] += self.data.pop("outstanding", 0)
        self.queue = deque()
        if self.staged and not saved:
            self.data["recent"] = []
            for row in self.data["scores"].values():
                row.update(move_loss=0.0, direction_loss=0.0, direction_correct=0.0)
        self.refresh()

    def refresh(self):
        combined = {
            key: [a + b for a, b in zip(self.params[key], self.data[field])]
            for key, field in (("trained", "updates"), ("totals", "totals"))
        }
        self.means = conditional_means(combined)

    def predict(self, channels):
        x = {k: inputs(channels[k], self.params["models"][k]) for k in NETWORKS}
        calls = {k: logistic(self.data["weights"][k], x[k]) for k in NETWORKS}
        calls["frequency"] = self.params["frequency"]
        return x, calls, {k: expected(self.means, p) for k, p in calls.items()}

    def compare(self, joint, means):
        # Reuse the exact normalized inputs and incumbent forecast at issue.
        x, existing, _ = joint
        calls = {k: existing[k] for k in NETWORKS}
        for k in NETWORKS:
            calls["split_" + k] = predict(self.data["weights"][k], x[k])
        return x, calls, {k: expected(means, p) for k, p in calls.items()}

    def score_stages(self, calls, y):
        self._auc.clear()
        recent = self.data["recent"]
        recent.append([y, {k: separate(p) for k, p in calls.items()}])
        del recent[:-100]
        for k, (move, up) in recent[-1][1].items():
            row = self.data["scores"][k]
            row["move_loss"] += (move - (y != NEITHER)) ** 2
            if y != NEITHER:
                row["direction_loss"] += (up - (y == UP)) ** 2
                row["direction_correct"] += 0.5 if up == 0.5 else int((up > 0.5) == (y == UP))

    def mature(self, now, buy, sell, segment):
        d = self.data
        while self.queue and self.queue[0][0] + self.seconds * 1000 + LATENCY_MS <= now:
            start, origin, ask, bid, (x, calls, values) = self.queue.popleft()
            if now - start - self.seconds * 1000 > MAX_DELAY or not buy or not sell:
                d["dropped"] += 1
                continue
            y, net = result(ask, bid, buy, sell)
            interrupted = origin != segment
            if start >= d["until"]:
                d["until"] = now
                d["checks"][y] += 1
                d["interrupted_checks"] += int(interrupted)
                d["last"] = dict(
                    issued=start,
                    settled=now,
                    outcome=y,
                    net_bp=net,
                    interrupted=interrupted,
                    calls=calls,
                )
                for k, p in calls.items():
                    row = d["scores"][k]
                    before = row["brier"]
                    grade(row, p, y, values[k])
                    if not interrupted:
                        row["continuous"] += row["brier"] - before
                if self.staged:
                    self.score_stages(calls, y)
            d["updates"][y] += 1
            d["totals"][y] += net
            d["interrupted"] += int(interrupted)
            self.train(x, y)

    def train(self, x, y):
        d = self.data
        for k in NETWORKS:
            if self.staged:
                update(d["weights"][k], x[k], y)
                continue
            # Bounded normalized step on the original, pre-outcome features.
            rate = 0.025 / max(1.0, sum(v * v for v in x[k]))
            learn(d["weights"][k], x[k], y, rate)
        if not self.staged:
            self.refresh()

    def report(self, current):
        d = self.data
        n = sum(d["checks"])
        continuous = n - d["interrupted_checks"]
        scores = {}
        for k, row in d["scores"].items():
            scores[k] = dict(
                row,
                brier=row["brier"] / n if n else None,
                continuous=row["continuous"] / continuous if continuous else None,
                p=current[1][k] if current else None,
                value=current[2][k] if current else None,
            )
            if self.staged:
                signs = sum(d["checks"][:2])
                # The rolling ranks change only when another disjoint check
                # settles. Reuse them across the intervening public snapshots.
                if k not in self._auc:
                    recent = d["recent"]
                    self._auc[k] = (
                        auc([(v[k][0], y != NEITHER) for y, v in recent]),
                        auc([(v[k][1], y == UP) for y, v in recent if y != NEITHER]),
                    )
                move, up = separate(current[1][k]) if current else (None, None)
                scores[k].update(
                    move=move,
                    up_given_move=up,
                    move_brier=row["move_loss"] / n if n else None,
                    direction_brier=row["direction_loss"] / signs if signs else None,
                    move_auc=self._auc[k][0],
                    direction_auc=self._auc[k][1],
                )
        return dict(
            seconds=self.seconds,
            tests=n,
            checks=d["checks"],
            trained=self.params["trained"],
            updates=d["updates"],
            interrupted=d["interrupted"],
            continuous=continuous,
            dropped=d["dropped"],
            pending=len(self.queue),
            last=d["last"],
            scores=scores,
        )


class EncoderReadout(Readout):
    """Score incumbent two-stage and joint forecasts against their trainable twins."""

    def __init__(self, seconds, params, saved, encoders, joint, paired):
        self.adaptive = encoders
        initial = {
            **joint.data["weights"],
            **{"split_" + k: v for k, v in paired.data["weights"].items()},
        }
        super().__init__(seconds, params, saved, initial)
        if not saved:
            for k in MODELS:
                self.data["scores"]["adaptive_" + k] = dict(self.data["scores"][k])

    def forecast(self, original, features, example, means):
        calls = dict(original[1])
        for key in MODELS:
            x = inputs(features[key], self.params["models"][architecture(key)])
            calls["adaptive_" + key] = predict_head(key, self.data["weights"][key], x)
        return example, calls, {k: expected(means, p) for k, p in calls.items()}

    def train(self, example, y):
        for key in MODELS:
            self.adaptive.train(
                key, self.data["weights"][key], self.params["models"][architecture(key)], *example, y
            )


class PaperRun:
    """The original and the paired experiment use identical execution and scoring clocks."""

    def __init__(self, bundle, state, arms, heads):
        if state and state.get("id") != bundle["id"]:
            raise ValueError("paper run requires its original bundle")
        self.bundle = bundle
        self.arms = arms
        self.heads = heads
        self.stats = state.get("stats") or dict(
            ready_ms=None, decisions=0, quoted=0, issued=0, signals={k: 0 for k in arms}
        )
        self.wallets = {k: Wallet(state.get("wallets", {}).get(k)) for k in arms}
        self.exits = state.get("exits", {})
        self.signals = {
            k: deque(state.get("entry_signals", {}).get(k, []), maxlen=HISTORY + 2) for k in arms
        }
        self.segment = 0
        self.issued = self.reading = self.current = self.order = None

    @property
    def fill_count(self):
        return sum(w.count for w in self.wallets.values())

    def checkpoint(self):
        return dict(
            id=self.bundle["id"],
            stats=self.stats,
            exits=self.exits,
            heads={h: dict(head.data, outstanding=len(head.queue)) for h, head in self.heads.items()},
            wallets={k: vars(w) for k, w in self.wallets.items()},
            entry_signals={k: list(v) for k, v in self.signals.items()},
        )

    def suspend(self):
        # A fixed-time outcome can still be observed on a fresh, timely exit.
        # Never retain an unfilled entry, stale forecast or partial raw window.
        self.segment += 1
        self.reading = self.current = self.order = None

    def issue(self, now, reading, calls):
        self.current = calls
        self.reading = reading
        if self.stats["ready_ms"] is None:
            self.stats["ready_ms"] = now
        self.stats["decisions"] += 1
        entries = set()
        for key, (k, h) in self.arms.items():
            if calls[str(h)][2][k] > 0:
                entries.add(key)
                self.stats["signals"][key] += 1
                record_signal(self.signals[key], now, "candle")
        self.order = now, entries, calls

    def settle(self, now, bids, asks):
        buy, sell = vwap(asks), vwap(bids)
        for head in self.heads.values():
            head.mature(now, buy, sell, self.segment)
        order = self.order
        if order and now >= order[0] + LATENCY_MS:
            self.order = None
        else:
            order = None
        if not buy or not sell:
            return
        mid = (bids[0][0] + asks[0][0]) / 2
        closed = set()
        for key, due in list(self.exits.items()):
            if now >= due + LATENCY_MS:
                step = Step(key, due, "depth", (), (), mid, buy, sell, now)
                self.wallets[key].execute(step, (0, 0))
                del self.exits[key]
                closed.add(key)
        if not order or now - order[0] > MAX_DELAY:
            return
        start, entries, calls = order
        self.stats["quoted"] += 1
        if self.issued is None or start - self.issued >= self.bundle["stride_s"] * 1000:
            self.issued = start
            self.stats["issued"] += 1
            for h, head in self.heads.items():
                head.queue.append((start, self.segment, buy, sell, calls[h]))
        for key in entries - closed:
            wallet = self.wallets[key]
            before = wallet.count
            wallet.execute(Step(key, start, "candle", (), (), mid, buy, sell, now), (1, 1))
            if before != wallet.count:
                self.exits[key] = start + self.arms[key][1] * 1000

    def report(self, now, mid):
        current = self.current if mid else None
        return dict(
            **self.stats,
            reading=self.reading if current else None,
            id=self.bundle["id"],
            stride_s=self.bundle["stride_s"],
            history={k: self.bundle[k] for k in ("train", "validation", "test", "heldout")}
            if "heldout" in self.bundle
            else None,
            forecasts=[head.report(current[h] if current else None) for h, head in self.heads.items()],
            exits=self.exits,
            wallets={k: w.report(mid) for k, w in self.wallets.items()},
            entry_signals={
                k: [r for r in rows if r[0] > now - HISTORY * 1000] for k, rows in self.signals.items()
            },
        )


class HorizonTrial(PaperRun):
    """One shared decision per eligible closed second, with optional matched wallets."""

    def __init__(self, lib, base, bundle, saved=None, stages=None, tune=False):
        state = saved or {}
        self.encoders = Encoders(lib, base)
        self.context = Context()
        self.raw = deque(maxlen=STEPS + 1)
        self.paired = None
        self.tuning = None
        if (tune and stages is None) or ("tuning" in state and not tune):
            raise ValueError("encoder comparison requires the paired experiment")
        if stages is None and "paired" in state:
            raise ValueError("missing two-stage package for saved experiment")

        def heads(src, params=None):
            return {
                h: Readout(
                    int(h),
                    bundle["stats"][h],
                    src.get("heads", {}).get(h),
                    params[h] if params else None,
                )
                for h in map(str, HORIZONS)
            }

        super().__init__(bundle, state, ARMS, heads(state))
        if stages is not None:
            pair = state.get("paired", {})
            metadata = dict(bundle, id=stages["id"], heldout=stages["heldout"])
            self.paired = PaperRun(metadata, pair, MATCHED, heads(pair, stages["stats"]))
        if tune:
            saved_run = state.get("tuning", {})
            version = dict(id="encoder-v1-" + stages["id"], stride_s=bundle["stride_s"])
            self.adaptive = TrainableEncoders(
                lib, self.encoders, saved_run["encoders"] if saved_run else None
            )
            readouts = {
                h: EncoderReadout(
                    int(h),
                    bundle["stats"][h],
                    saved_run["heads"][h] if saved_run else None,
                    self.adaptive,
                    head,
                    self.paired.heads[h],
                )
                for h, head in self.heads.items()
            }
            self.tuning = PaperRun(version, saved_run, TUNING, readouts)

    @property
    def fill_count(self):
        return super().fill_count + sum(r.fill_count for r in (self.paired, self.tuning) if r)

    def checkpoint(self):
        state = super().checkpoint()
        if self.paired:
            state["paired"] = self.paired.checkpoint()
        if self.tuning:
            state["tuning"] = dict(self.tuning.checkpoint(), encoders=self.adaptive.checkpoint())
        return state

    def report(self, now, mid):
        data = super().report(now, mid)
        if self.paired:
            data["paired"] = self.paired.report(now, mid)
        if self.tuning:
            data["tuning"] = dict(
                self.tuning.report(now, mid), encoders=deepcopy(self.adaptive.stats), max_step=RATE
            )
        return data

    def suspend(self):
        super().suspend()
        self.raw.clear()
        if self.paired:
            self.paired.suspend()
        if self.tuning:
            self.tuning.suspend()

    def settle(self, now, bids, asks):
        super().settle(now, bids, asks)
        if self.paired:
            self.paired.settle(now, bids, asks)
        if self.tuning:
            self.tuning.settle(now, bids, asks)

    def observe(self, now, source, bids, asks, trade):
        if source == "candle":
            if len(self.raw) == STEPS + 1:
                events = Events()
                for stamp, b, a, print_row in self.raw:
                    x = events.append(stamp, (b[0][0] + a[0][0]) / 2, b, a, print_row)
                self.decide(now, x)
            return
        self.raw.append((now, bids, asks, trade))
        if source == "trade":
            self.context.add_trade(now // 1000, trade[2])
        else:
            self.context.add_book(now // 1000, bids, asks)
            self.settle(now, bids, asks)

    def decide(self, now, window):
        context = self.context.features(now // 1000)
        channels = self.encoders.features(window, context)
        self.predict(now, window, context, channels)

    def predict(self, now, window, context, channels):
        calls = {h: head.predict(channels) for h, head in self.heads.items()}
        reading = dict(ms=now, source="candle", coverage=context[::7])
        self.issue(now, reading, calls)
        if self.paired:
            paired = {
                h: head.compare(calls[h], self.heads[h].means) for h, head in self.paired.heads.items()
            }
            self.paired.issue(now, reading, paired)
        if self.tuning:
            # One immutable event tensor and context shared by all delayed horizons.
            example = (window, context)
            features = {key: self.adaptive.encode(key, *example) for key in MODELS}
            comparison = {
                h: head.forecast(paired[h], features, example, self.heads[h].means)
                for h, head in self.tuning.heads.items()
            }
            self.tuning.issue(now, reading, comparison)
