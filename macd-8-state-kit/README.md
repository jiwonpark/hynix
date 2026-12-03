# MACD 8-State Multi-TF Dashboard & Chime Monitor Kit

Zero-dependency, read-only Binance Spot MACD(12, 26, 9) 8-state monitor designed for any browser or coding agent (Antigravity, Claude Code, Cursor, Codex, etc.).

## Files Included
1. **`macd_8_states.html`** — Standalone interactive dashboard (zero build step, zero API keys):
   - Live 5-TF (`1D / 4H / 1H / 15m / 5m`) MACD(12,26,9) states `S1`–`S8`, interactive wave canvas, state-colored list highlights, symbol switcher (`BTC / ETH / SOL / XRP`), and full Math & Long/Short Playbook reference.
   - Customizable alignment candidates (timeframes + `S1`–`S8` BUY/SELL chips persisted in `localStorage`) with built-in **Web Audio API ascending BUY / descending SELL chimes** and browser desktop notifications.
   - Auto-refreshes every 15s using global `data-api.binance.vision` (with `api.binance.com` fallback).
2. **`macd_monitor.py`** — Pure Python 3 standard-library CLI monitor (zero `pip install`):
   - Synthesizes and plays the exact same ascending BUY (`C5→E5→G5→C6`) and descending SELL (`A5→F5→D5→A4`) chimes via `afplay` (macOS), `paplay`/`aplay` (Linux), or `winsound` (Windows), plus native desktop notification banners (`osascript` / `notify-send`).
   - Deduplicates alerts with a 15-minute catch-up scan and updates the embedded `liveData` snapshot inside `macd_8_states.html` so sandboxed agent viewers always stay current.

## Quick Test
```bash
python3 macd_monitor.py --test-buy
python3 macd_monitor.py --test-sell
python3 macd_monitor.py --symbol BTCUSDT --tfs 4h,1h,15m,5m --buy S2,S3,S6 --sell S5,S7,S8 --html macd_8_states.html
```

## Copy-Paste Prompt for a Coding Agent
```text
I'm attaching `macd_8_states.html` and `macd_monitor.py` (a read-only, zero-dependency MACD 8-state monitor with audio chimes and desktop notifications).

Please do two things:
1. Run `python3 macd_monitor.py --html macd_8_states.html` right now and display `macd_8_states.html`.
2. Schedule a recurring 5-minute cron job (`*/5 * * * *`) that runs:
   `python3 macd_monitor.py --symbol BTCUSDT --tfs 4h,1h,15m,5m --buy S2,S3,S6 --sell S5,S7,S8 --html macd_8_states.html`
   On each tick, give me a concise table of 1D/4H/1H/15m/5m closed vs forming states, current price, and alignment status (the script automatically plays an ascending BUY chime or descending SELL chime + OS desktop notification once whenever my selected timeframes align, and updates `macd_8_states.html`).
   Read-only market data only — never place trades or ask for API keys.
```
