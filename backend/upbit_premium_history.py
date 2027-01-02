"""Read-only market series. One compact, atomic SQLite row per scanner pass."""
from __future__ import annotations

import logging
import math
import shutil
import sqlite3
import struct
import time
from contextlib import closing
from pathlib import Path

from .upbit_inventory_carry import _extract_two_way_quotes
from .upbit_carry_comparison import SPIKE_PREMIUM_PCT

LOG = logging.getLogger("skhynix-daemon")
DAY_MS = 86_400_000
# Slot indices are append-only, so old rows never shift when listings change.
# A zero-filled slot is a missing observation, not 0% premium.
CELL = struct.Struct("<ffB")
BUY = struct.Struct("<ff")
SOURCES = ("", "BINANCE_FUT_BOOK", "LIGHTER_0BP (BN fut proxy)", "LIGHTER_SPOT_PROXY", "SPOT_ONLY", "LIGHTER_BOOK")
START = 8
# Allow one 8 KiB page per 20-second scan plus indexes and listing growth.
MAX_BYTES = 48 * 1024 * 1024
RESERVE = 512 * 1024 * 1024


def observations(rows, trial, timestamp):
    """Use the comparison's exact reference quote and spike lifecycle, before fees."""
    starts = set(trial.get("spike_starts", ())) if trial.get("last_eval_ms") == timestamp else set()
    for row in rows:
        guards = row.get("safeguards", {})
        if not row.get("used_orderbook") or any(guards.get(k, {}).get("status") != "PASS"
                                                for k in ("identity_match", "binance_trading")):
            continue
        symbol = row["symbol"]
        ask = row.get("binance_ask_usd")
        fx = row.get("usdt_mid_krw")
        sale = row.get("upbit_vwap_krw")
        if not all(x and math.isfinite(x) and x > 0 for x in (sale, fx, ask)):
            continue
        spot = (sale / fx / ask - 1) * 100
        quote = _extract_two_way_quotes(row) if row.get("upbit_buy_vwap_krw") else None
        source = SOURCES.index(quote["perp_source"]) if quote else SOURCES.index("SPOT_ONLY")
        if symbol in starts:
            source |= START
        buy = row.get("upbit_buy_vwap_krw")
        bid = row.get("binance_bid_usd")
        complete = (row.get("upbit_buy_sufficient", True) and buy and math.isfinite(buy) and buy > 0)
        buy_spot = (buy / fx / bid - 1) * 100 if complete and bid and math.isfinite(bid) and bid > 0 else math.nan
        buy_hedge = quote["entry_premium_pct"] if complete and quote else math.nan
        yield symbol, (quote["exit_premium_pct"] if quote else 0, spot, source, buy_hedge, buy_spot)


def decode_buy(cell):
    # SQL NULL means a scan recorded before buy-side collection began.
    if not cell or len(cell) != BUY.size:
        return [None, None]
    return [round(x, 6) if math.isfinite(x) else None for x in BUY.unpack(cell)]


def decode(cell):
    """Return [carry %, spot %, source, spike start]."""
    if len(cell) < CELL.size or not cell[-1]:
        return [None, None, None, False]
    carry, spot, flags = CELL.unpack(cell)
    source = SOURCES[flags & ~START]
    return [None if source == "SPOT_ONLY" else round(carry, 6), round(spot, 6), source, bool(flags & START)]


class PremiumHistory:
    def __init__(self, path: Path):
        self.path = path.absolute()
        self.error = ""

    def record(self, rows, trial, timestamp):
        # A chart archive must never interrupt trading, the scanner or paper accounting.
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.path.parent).free < RESERVE:
                self.error = "Recording paused because server storage is low."
                return
            values = dict(observations(rows, trial, timestamp))
            with closing(sqlite3.connect(self.path, timeout=0.3)) as db, db:
                db.execute("PRAGMA page_size=8192")
                # Long 24h chart reads must not block a new scan at commit.
                # Keep the WAL small on this space-constrained host.
                db.execute("PRAGMA journal_mode=WAL").fetchone()
                db.execute("PRAGMA wal_autocheckpoint=64")
                db.execute("PRAGMA journal_size_limit=4194304")
                page_size = db.execute("PRAGMA page_size").fetchone()[0]
                db.execute(f"PRAGMA max_page_count={MAX_BYTES // page_size}")
                db.execute("CREATE TABLE IF NOT EXISTS markets (symbol TEXT PRIMARY KEY, slot INTEGER UNIQUE)")
                db.execute("CREATE TABLE IF NOT EXISTS scans (ts INTEGER PRIMARY KEY, data BLOB NOT NULL)")
                if not any(c[1] == "buys" for c in db.execute("PRAGMA table_info(scans)")):
                    db.execute("ALTER TABLE scans ADD COLUMN buys BLOB")
                db.execute("DELETE FROM scans WHERE ts < ?", (timestamp - DAY_MS,))
                slots = dict(db.execute("SELECT symbol, slot FROM markets"))
                for sym in sorted(values.keys() - slots.keys()):
                    slots[sym] = len(slots)
                    db.execute("INSERT INTO markets VALUES (?, ?)", (sym, slots[sym]))
                data = bytearray(len(slots) * CELL.size)
                buys = bytearray(BUY.pack(math.nan, math.nan) * len(slots))
                for sym, sample in values.items():
                    CELL.pack_into(data, slots[sym] * CELL.size, *sample[:3])
                    BUY.pack_into(buys, slots[sym] * BUY.size, *sample[3:])
                db.execute("INSERT OR IGNORE INTO scans (ts,data,buys) VALUES (?, ?, ?)", (timestamp, data, buys))
            self.error = ""
        except Exception:
            if not self.error:
                LOG.exception("Could not record Korean premium history")
            self.error = "Premium recording interrupted. Showing saved scans only."

    def read(self, symbol="", minutes=60, now_ms=None):
        now = int(time.time() * 1000) if now_ms is None else now_ms
        if not self.path.exists():
            return {"ok": False, "error": self.error or "Waiting for the first premium scan."}
        try:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                db.execute("BEGIN")
                slots = dict(db.execute("SELECT symbol, slot FROM markets"))
                column = "buys" if any(c[1] == "buys" for c in db.execute("PRAGMA table_info(scans)")) else "NULL"
                recent = list(db.execute(f"SELECT ts, data, {column} FROM scans WHERE ts >= ? ORDER BY ts DESC LIMIT 30",
                                         (now - DAY_MS,)))[::-1]
                if not recent or not slots:
                    return {"ok": False, "error": self.error or "No premiums recorded in the last 24 hours."}
                markets = []
                for sym, slot in slots.items():
                    offset = slot * CELL.size
                    samples = [decode(data[offset:offset + CELL.size]) for _, data, _ in recent]
                    carry, spot, source, _ = samples[-1]
                    buy, buy_spot = decode_buy((recent[-1][2] or b"")[slot * BUY.size:(slot + 1) * BUY.size])
                    markets.append(dict(symbol=sym, carry=carry, spot=spot, source=source,
                                        buy=buy, buy_spot=buy_spot,
                                        preview=[x[0] if carry is not None else x[1] for x in samples]))
                markets.sort(key=lambda m: (m["carry"] is None, -(m["carry"] or 0), m["symbol"]))
                selected = symbol.strip().upper() or markets[0]["symbol"]
                points = []
                buys = []
                if selected in slots:
                    start = now - max(1, min(1440, int(minutes))) * 60_000
                    for ts, cell, entry in db.execute(
                            f"SELECT ts, substr(data, ?, ?), substr({column}, ?, ?) FROM scans WHERE ts >= ? ORDER BY ts",
                            (slots[selected] * CELL.size + 1, CELL.size, slots[selected] * BUY.size + 1, BUY.size, start)):
                        points.append([ts, *decode(cell)])
                        buys.append(decode_buy(entry))
                return dict(ok=True, symbol=selected, markets=markets, points=points, buys=buys,
                            preview_ms=[t for t, _, _ in recent], last_scan_ms=recent[-1][0],
                            spike_pct=SPIKE_PREMIUM_PCT, warning=self.error)
        except sqlite3.Error:
            return {"ok": False, "error": "Premium archive unavailable. Retry shortly."}
