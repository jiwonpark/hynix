"""Single writer. No authenticated endpoints, user configuration or trading imports."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import time

import aiohttp

if __package__:
    from .comparison import Comparison
    from .paper import BAR, BOOK, TRADE, Experiment, FeedGap, STREAMS, check_time
    from .sequence import SequenceTrial, library
    from .large_moves import LargeMoves, pretrained_bundle
    from .horizon_trial import HorizonTrial, load_bundle
    from .stages import load_stages
else:
    from comparison import Comparison
    from paper import BAR, BOOK, TRADE, Experiment, FeedGap, STREAMS, check_time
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
    """Serialize on the model thread. Move only the immutable bytes to disk."""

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


# Keep wall-clock receipt times independent of neural inference, scoring and
# serialization. Live presentation and bounded in-order replay are separate.
QUEUE_LIMIT = 512
LIVE_QUEUE_MS = 1000
MAX_QUEUE_MS = 5000
STALL_MS = {BOOK: 3000, BAR: 4000, TRADE: 60000}


@dataclass(frozen=True)
class Packet:
    ms: int
    message: dict = None
    error: str = ""
    discarded: int = 0


def offer(inbox, packet):
    """Single asyncio producer. Never block receipt behind an overloaded model."""
    if inbox.full():
        dropped = 0
        while not inbox.empty():
            old = inbox.get_nowait()
            dropped += old.discarded + int(old.message is not None)
        inbox.put_nowait(Packet(packet.ms, discarded=dropped))
    inbox.put_nowait(packet)


async def read_socket(ws, inbox):
    last = dict.fromkeys(STALL_MS, now_ms())
    previous = {}
    while True:
        frame = await ws.receive(timeout=3)
        received = now_ms()
        if frame.type != aiohttp.WSMsgType.TEXT:
            raise ConnectionError("stream closed")
        for channel, maximum in STALL_MS.items():
            if received - last[channel] > maximum:
                raise ConnectionError(f"stalled {channel}")
        msg = frame.json()
        if not isinstance(msg, dict) or msg.get("stream") not in STREAMS:
            raise ValueError("unexpected stream")
        stream = msg["stream"]
        data = msg["data"]
        # A repeated book or an open candle is not a stream heartbeat.
        if stream == BAR:
            if data["k"]["x"] is not True:
                continue
            seq = int(data["k"]["T"])
        else:
            seq = int(data["t" if stream == TRADE else "lastUpdateId"])
        try:
            if stream != BOOK:
                check_time(stream, received, seq if stream == BAR else int(data["T"]))
        except FeedGap:
            # Still notify the model of the gap. A stream of exclusively old
            # frames must eventually trip the same watchdog as a silent one.
            pass
        else:
            if seq > previous.get(stream, 0):
                previous[stream] = seq
                last[stream] = received
        offer(inbox, Packet(received, msg))


async def receive(inbox):
    delay = 1
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
        while True:
            opened = None
            try:
                async with session.ws_connect(URL, heartbeat=15, max_msg_size=65536) as ws:
                    opened = time.monotonic()
                    await read_socket(ws, inbox)
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError,
                    KeyError, ValueError, TypeError, OverflowError) as exc:
                if opened is not None and time.monotonic() - opened > 30:
                    delay = 1
                print(f"Feed retry in {delay}s: {type(exc).__name__} {exc}", flush=True)
                offer(inbox, Packet(now_ms(), error=f"Reconnecting in {delay}s"))
                await asyncio.sleep(delay)
                delay = min(30, delay * 2)


class Worker:
    """One owner for all models, paper wallets and published snapshots."""

    def __init__(self, exp, checkpoints, public):
        self.exp = exp
        self.checkpoints = checkpoints
        self.public = public
        self.last_publish = 0
        self.expired = False
        self.catching_up = False
        self.health = dict(started_ms=now_ms(), reconnects=0, discarded=0,
                           max_queue_ms=0, buffered=0, resets={}, last_reset=None)

    def publish(self, now, error=""):
        self.catching_up = not error and now_ms() - now > LIVE_QUEUE_MS
        if self.catching_up:
            error = "Catching up on buffered market data"
        snapshot = self.exp.snapshot(now, error)
        snapshot["feed"] = self.health
        write_atomic(self.public, encode(snapshot))
        self.last_publish = now

    def invalidate(self, packet, reason, age=None):
        self.exp.data["gaps"] += 1
        self.exp.reset()
        resets = self.health["resets"]
        resets[reason] = resets.get(reason, 0) + 1
        self.health["last_reset"] = dict(ms=packet.ms, reason=reason, age_ms=age)
        if packet.error:
            self.health["reconnects"] += 1
            self.publish(packet.ms, packet.error)
        elif resets[reason] <= 3 or resets[reason] % 100 == 0:
            print(f"Feed reset: {reason}, age_ms={age}, count={resets[reason]}", flush=True)

    def process(self, batch):
        for packet in batch:
            if packet.error:
                self.invalidate(packet, "transport")
                continue
            if packet.discarded:
                self.health["discarded"] += packet.discarded
                self.invalidate(packet, "queue overflow")
                continue
            now = packet.ms
            lag = now_ms() - now
            self.health["queue_ms"] = lag
            self.health["max_queue_ms"] = max(lag, self.health["max_queue_ms"])
            if not 0 <= lag <= MAX_QUEUE_MS:
                self.health["discarded"] += 1
                if not self.expired:
                    self.invalidate(packet, "queue delay", lag)
                self.expired = True
                continue
            self.expired = False
            # A complete burst may have arrived on time even if inference ran
            # behind it. Replay each frame against the same earlier frames, at
            # its actual receipt time. Never advance the clock to a later quote.
            if lag > LIVE_QUEUE_MS:
                self.health["buffered"] += 1
            msg = packet.message
            age = None
            try:
                if msg["stream"] == TRADE:
                    age = now - int(msg["data"]["T"])
                    self.health["trade_age_ms"] = age
                elif msg["stream"] == BAR:
                    age = now - int(msg["data"]["k"]["T"])
                    self.health["close_age_ms"] = age
                self.exp.ingest(msg, now)
            except FeedGap as exc:
                self.invalidate(packet, str(exc), age)
                continue
            except (KeyError, ValueError, TypeError, OverflowError) as exc:
                # Discard malformed market inputs without echoing untrusted
                # fields into the public report.
                self.invalidate(packet, "invalid message", age)
                print(f"Invalid market message: {type(exc).__name__} {exc}", flush=True)
                continue
            # Only a book can settle a fill. Periodic saves also run when
            # waiting for a fresh book.
            if msg["stream"] == BOOK or now - self.checkpoints.last_ms >= 15000:
                self.checkpoints.update(self.exp, now)
        # Publish only once when draining a burst. Keep the original receipt
        # time, so delayed snapshots cannot make an old quote look fresh.
        last = batch[-1]
        behind = now_ms() - last.ms > LIVE_QUEUE_MS
        if not last.error and (behind != self.catching_up or
                               not behind and last.ms - self.last_publish >= 950):
            self.publish(last.ms)


async def consume(inbox, worker, pool):
    loop = asyncio.get_running_loop()
    while True:
        batch = [await inbox.get()]
        while len(batch) < 32 and not inbox.empty():
            batch.append(inbox.get_nowait())
        await loop.run_in_executor(pool, worker.process, batch)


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
    checkpoints = Checkpoints(state)
    worker = Worker(exp, checkpoints, public)
    inbox = asyncio.Queue(maxsize=QUEUE_LIMIT)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="models") as pool:
            tasks = [asyncio.create_task(receive(inbox)), asyncio.create_task(consume(inbox, worker, pool))]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        # Join any in-flight model batch before taking the final checkpoint.
        checkpoints.close(exp)
        worker.publish(now_ms(), "Worker stopped")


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
