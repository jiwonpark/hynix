"""Single writer. No authenticated endpoints, user configuration or trading imports."""
import argparse
import asyncio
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
else:
    from comparison import Comparison
    from paper import Experiment, STREAMS
    from sequence import SequenceTrial, library

URL = "wss://data-stream.binance.vision/stream?streams=" + "/".join(STREAMS)


def now_ms():
    return time.time_ns() // 1_000_000


def publish(path, obj, durable=False):
    temp = path.with_suffix(".tmp")
    with temp.open("w") as f:
        json.dump(obj, f, allow_nan=False, separators=(",", ":"))
        if durable:
            f.flush()
            os.fsync(f.fileno())
    temp.replace(path)


async def run(state, public):
    saved = json.loads(state.read_text()) if state.exists() else None
    previous = (saved or {}).get("comparison", {})
    trial = SequenceTrial(library(), previous.get("sequence"))
    exp = Experiment(now_ms(), saved, comparison=Comparison(previous, trial=trial))
    delay = 1
    checkpoint = last_publish = last_fills = 0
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
                            fills = exp.fill_count
                            if fills != last_fills or now - checkpoint >= 15000:
                                publish(state, exp.checkpoint(), durable=True)
                                last_fills, checkpoint = fills, now
                            if now - last_publish >= 950:
                                publish(public, exp.snapshot(now))
                                last_publish = now
                except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError,
                        KeyError, ValueError, TypeError, OverflowError) as exc:
                    print(f"Feed retry in {delay}s: {type(exc).__name__} {exc}", flush=True)
                    exp.data["gaps"] += 1
                    exp.reset()
                    publish(public, exp.snapshot(now_ms(), f"Reconnecting in {delay}s"))
                    await asyncio.sleep(delay)
                    delay = min(30, delay * 2)
    finally:
        publish(state, exp.checkpoint(), durable=True)
        publish(public, exp.snapshot(now_ms(), "Worker stopped"))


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
