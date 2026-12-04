import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.upbit_book_monitor import (
    UpbitBookMonitor,
    _coalesce_books,
    _peek_code,
    accepted_market,
    in_morning_window,
    level1_ofi_krw,
    touch_events,
)

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]


def book(bid_px, bid_sz, ask_px, ask_sz):
    return {"orderbook_units": [{
        "bid_price": bid_px, "bid_size": bid_sz,
        "ask_price": ask_px, "ask_size": ask_sz,
    }]}


class BookPressureTests(unittest.TestCase):
    def test_level1_signs(self):
        # Ask 101 → 103, bid unchanged: the offer stepped up, so the previous ask notional is buy flow.
        self.assertAlmostEqual(level1_ofi_krw(100, 2, 100, 2, 101, 1, 103, 1), 101)
        self.assertEqual(touch_events(100, 100, 101, 103), (1, 0))
        # Bid 100 size 2 hit down to 99: the previous bid notional is sell flow.
        self.assertAlmostEqual(level1_ofi_krw(100, 2, 99, 1, 101, 1, 101, 1), -200)
        self.assertEqual(touch_events(100, 99, 101, 101), (0, 1))
        # Same bid price, size 1 → 2, is buy flow of the added notional.
        self.assertAlmostEqual(level1_ofi_krw(100, 1, 100, 2, 101, 1, 101, 1), 100)
        # Same bid price, size 2 → 1, is sell flow.
        self.assertAlmostEqual(level1_ofi_krw(100, 2, 100, 1, 101, 1, 101, 1), -100)
        # Same ask price, size 1 → 2, is sell flow.
        self.assertAlmostEqual(level1_ofi_krw(100, 1, 100, 1, 101, 1, 101, 2), -101)
        # Same ask price, size 2 → 1, is buy flow. A pulled offer is not a resting wall.
        self.assertAlmostEqual(level1_ofi_krw(100, 1, 100, 1, 101, 2, 101, 1), 101)

    def test_window_keeps_only_the_recent_bucket(self):
        monitor = UpbitBookMonitor()
        monitor.apply_book("KRW-AAA", book(100, 2, 101, 1), 0)
        monitor.apply_book("KRW-AAA", book(100, 2, 103, 1), 0)
        monitor.apply_book("KRW-BBB", book(50, 1, 51, 1), 0)
        monitor.apply_book("KRW-BBB", book(50, 1, 80, 1), 0)
        monitor.apply_book("KRW-AAA", book(100, 2, 105, 1), 120_000)
        monitor.apply_book("USDT-BTC", book(1, 1, 2, 1), 120_000)
        snap = monitor.snapshot(60, None, 130_000, datetime(2026, 12, 4, 8, 59, tzinfo=KST))
        self.assertEqual(snap["window_seconds"], 60)
        self.assertFalse(snap["morning"])
        self.assertEqual(snap["flow"][0]["market"], "KRW-AAA")
        self.assertAlmostEqual(snap["flow"][0]["flow_krw"], 103)
        self.assertNotIn("USDT-BTC", [row["market"] for row in snap["flow"]])
        self.assertNotIn("updated_ms", snap["flow"][0])

    def test_morning_flag_and_five_minute_window(self):
        self.assertTrue(in_morning_window(datetime(2026, 12, 4, 9, 30, tzinfo=KST)))
        self.assertFalse(in_morning_window(datetime(2026, 12, 4, 8, 59, tzinfo=KST)))
        self.assertFalse(in_morning_window(datetime(2026, 12, 4, 11, 0, tzinfo=KST)))
        monitor = UpbitBookMonitor()
        monitor.apply_book("KRW-AAA", book(10, 1, 11, 1), 1_000)
        snap = monitor.snapshot(200, "KRW-AAA", 2_000, datetime(2026, 12, 4, 10, 15, tzinfo=KST))
        self.assertTrue(snap["morning"])
        self.assertEqual(snap["window_seconds"], 300)
        self.assertEqual(snap["session_open_kst"], "09:00")
        self.assertEqual(snap["detail"]["market"], "KRW-AAA")

    def test_negative_day_change_is_stored_and_ranked(self):
        monitor = UpbitBookMonitor()
        monitor.set_names([
            {"market": "KRW-BTC", "korean_name": "비트코인", "english_name": "Bitcoin", "market_event": {"warning": True}},
            {"market": "KRW-ETH", "korean_name": "이더리움", "english_name": "Ethereum"},
        ])
        monitor.apply_tickers([
            {"market": "KRW-BTC", "signed_change_rate": -0.0463},
            {"market": "KRW-ETH", "signed_change_rate": 0.012},
            {"market": "KRW-BAD", "signed_change_rate": "nope"},
        ])
        self.assertAlmostEqual(monitor.day_change["KRW-BTC"], -0.0463)
        monitor.apply_book("KRW-BTC", book(100, 1, 101, 1), 1_000)
        monitor.apply_book("KRW-ETH", book(10, 1, 11, 1), 1_000)
        snap = monitor.snapshot(60, None, 2_000, datetime(2026, 12, 4, 14, 0, tzinfo=KST))
        self.assertEqual([row["market"] for row in snap["since_open"]], ["KRW-ETH", "KRW-BTC"])
        self.assertAlmostEqual(snap["since_open"][1]["since_open"], -0.0463)
        self.assertTrue(snap["since_open"][1]["warning"])
        self.assertFalse(snap["since_open"][0]["warning"])
        self.assertFalse(snap["morning"])
        self.assertTrue(snap["flow_nonpositive"])

    def test_simple_stream_keys_and_level_suffix(self):
        monitor = UpbitBookMonitor()
        payload = json.dumps({
            "code": "KRW-DDD.5",
            "timestamp": 5000,
            "obu": [{"bp": 10, "bs": 1, "ap": 11, "as": 2}],
        }).encode()
        monitor._on_message(payload)
        self.assertIn("KRW-DDD", monitor.books)
        self.assertAlmostEqual(monitor.books["KRW-DDD"].tilt, (10 - 22) / (10 + 22))

    def test_peek_reads_the_market_without_the_levels(self):
        self.assertEqual(_peek_code(b'{"type":"orderbook","code":"KRW-BTC","timestamp":1}'), "KRW-BTC")
        self.assertEqual(_peek_code(b'{"cd": "KRW-ETH.5"}'), "KRW-ETH")
        self.assertIsNone(_peek_code(b'{"code":"USDT-BTC"}'))
        self.assertIsNone(_peek_code(b"{}"))

    def test_coalesce_keeps_the_latest_book_per_market(self):
        first = json.dumps({"code": "KRW-BTC", "timestamp": 1000, "orderbook_units": [
            {"bid_price": 100, "bid_size": 1, "ask_price": 101, "ask_size": 1},
        ]}).encode()
        second = json.dumps({"code": "KRW-BTC", "timestamp": 2000, "orderbook_units": [
            {"bid_price": 102, "bid_size": 1, "ask_price": 103, "ask_size": 1},
        ]}).encode()
        other = json.dumps({"cd": "KRW-ETH.5", "tms": 1500, "obu": [
            {"bp": 10, "bs": 1, "ap": 11, "as": 1},
        ]}).encode()
        rows = _coalesce_books([first, other, "not-json", second])
        by_market = {market: (message, stamp) for market, message, stamp in rows}
        self.assertEqual(set(by_market), {"KRW-BTC", "KRW-ETH"})
        self.assertEqual(by_market["KRW-BTC"][1], 2000)
        self.assertEqual(by_market["KRW-ETH"][0]["cd"], "KRW-ETH.5")

    def test_market_gate(self):
        self.assertEqual(accepted_market("KRW-BTC"), "KRW-BTC")
        self.assertEqual(accepted_market(" KRW-1INCH "), "KRW-1INCH")
        self.assertIsNone(accepted_market("KRW-btc"))
        self.assertIsNone(accepted_market("BTC-KRW"))
        self.assertIsNone(accepted_market(""))

    def test_server_wires_the_read_only_route(self):
        text = (ROOT / "backend" / "server.py").read_text()
        self.assertIn("upbit_book_monitor.run()", text)
        self.assertIn('"/api/upbit/book-pressure"', text)
        route = text.split('"/api/upbit/book-pressure"', 1)[1].split("@app.get", 1)[0]
        self.assertNotIn("create_order", route)


if __name__ == "__main__":
    unittest.main()
