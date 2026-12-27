"""Single writer. No authenticated endpoints, user configuration or trading imports."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import time

import aiohttp

if __package__:
    from .comparison import Comparison
    from .paper import Experiment, STREAMS
    from .sequence import SequenceTrial, library
    from .large_moves import LargeMoves, pretrained_bundle
    from .horizon_trial import HorizonTrial, load_bundle
    from .stages import load_stages
else:
    from comparison import Comparison
    from paper import Experiment, STREAMS
    from sequence import SequenceTrial, library
    from large_moves import LargeMoves, pretrained_bundle
    from horizon_trial import HorizonTrial, load_bundle
    from stages import load_stages

URL = "wss://data-stream.binance.vision/stream?streams=" + "/".join(STREAMS)


def now_ms():
    return time.time_ns() // 1_000_000


def encode(obj):
    return json.dumps(obj, allow_nan=False, separators=(",", ":"))


def write_atomic(path, payload, durable=False):
    started = time.monotonic()
    temp = path.with_suffix(".tmp")
    with temp.open("w") as f:
        f.write(payload)
        if durable:
            f.flush()
            os.fsync(f.fileno())
    temp.replace(path)
    elapsed = time.monotonic() - started
    if durable and elapsed > .5:
        print(f"Slow paper checkpoint {elapsed:.3f}s", flush=True)


class Checkpoints:
    """Serialize on the feed thread. Move only the immutable bytes to disk."""

    def __init__(self, path):
        self.path = path
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="checkpoint")
        self.pending = None
        self.last_ms = self.last_fills = 0

    def update(self, exp, now):
        if self.pending is not None:
            if not self.pending.done():
                return  # Coalesce new fills into the next complete snapshot.
            self.pending.result()
            self.pending = None
        fills = exp.fill_count
        if fills != self.last_fills or now - self.last_ms >= 15000:
            payload = encode(exp.checkpoint())
            self.pending = self.pool.submit(write_atomic, self.path, payload, True)
            self.last_ms, self.last_fills = now, fills

    def close(self, exp):
        # An earlier write must never replace the final shutdown checkpoint.
        self.pool.shutdown(wait=True)
        write_atomic(self.path, encode(exp.checkpoint()), True)
        if self.pending is not None:
            self.pending.result()


async def run(state, public):
    saved = json.loads(state.read_text()) if state.exists() else None
    previous = (saved or {}).get("comparison", {})
    lib = library()
    sequence = previous.get("sequence", {})
    base = pretrained_bundle()
    large = LargeMoves(lib, sequence.get("large"), bundle=base)
    trial = SequenceTrial(lib, sequence, large=large)
    joint = load_bundle(base)
    horizons = HorizonTrial(lib, base, joint, (saved or {}).get("horizons"), load_stages(joint), tune=True)
    exp = Experiment(now_ms(), saved, comparison=Comparison(previous, trial=trial), horizons=horizons)
    delay = 1
    checkpoints = Checkpoints(state)
    last_publish = 0
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
            while True:
                try:
                    async with session.ws_connect(URL, heartbeat=15, max_msg_size=65536) as ws:
                        opened = now_ms()
                        while True:
                            frame = await ws.receive(timeout=3)
                            now = now_ms()
                            if frame.type != aiohttp.WSMsgType.TEXT:
                                raise ConnectionError("stream closed")
                            if (now - (exp.book_ms or opened) > 3000 or
                                    now - (exp.bar_ms or opened) > 4000 or
                                    now - (exp.print_ms or opened) > 60000):
                                raise ConnectionError("stream stalled")
                            exp.ingest(frame.json(), now)
                            if now - opened > 30000:
                                delay = 1
                            checkpoints.update(exp, now)
                            if now - last_publish >= 950:
                                write_atomic(public, encode(exp.snapshot(now)))
                                last_publish = now
                except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError,
                        KeyError, ValueError, TypeError, OverflowError) as exc:
                    print(f"Feed retry in {delay}s: {type(exc).__name__} {exc}", flush=True)
                    exp.data["gaps"] += 1
                    exp.reset()
                    write_atomic(public, encode(exp.snapshot(now_ms(), f"Reconnecting in {delay}s")))
                    await asyncio.sleep(delay)
                    delay = min(30, delay * 2)
    finally:
        checkpoints.close(exp)
        write_atomic(public, encode(exp.snapshot(now_ms(), "Worker stopped")))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--public", type=Path, required=True)
    args = parser.parse_args()
    if args.state.resolve() == args.public.resolve():
        parser.error("Separate private checkpoint and public snapshot required")
    task = asyncio.current_task()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    try:
        await run(args.state, args.public)
    except asyncio.CancelledError:
        pass


if __name__ == "__main__":
    asyncio.run(main())
