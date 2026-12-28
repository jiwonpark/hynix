# MACD 8-State Multi-TF Dashboard & Chime Monitor Kit

Zero-dependency, read-only Binance Spot MACD(12, 26, 9) 8-state monitor designed for **Windows, macOS, WSL, and Linux** — works standalone in any browser or inside any coding agent (Antigravity, Claude Code, Cursor, Codex, etc.).

## Files Included
1. **`macd_8_states.html`** — Standalone interactive dashboard (zero build step, zero API keys):
   - Works identically in Chrome, Edge, Safari, Firefox, or Brave on Windows/macOS/Linux.
   - Live 5-TF (`1D / 4H / 1H / 15m / 5m`) MACD(12,26,9) states `S1`–`S8`, interactive wave canvas, state-colored list highlights, symbol switcher (`BTC / ETH / SOL / XRP`), and full Math & Long/Short Playbook reference.
   - Customizable alignment candidates (timeframes + `S1`–`S8` BUY/SELL chips persisted in `localStorage`) + optional **4H EMA(50/200) macro trend gate** (blocks counter-trend chimes when enabled, with presets & custom fast/slow periods) and built-in **Web Audio API ascending BUY / descending SELL chimes** and browser desktop notifications.
   - Auto-refreshes every 15s using global `data-api.binance.vision` (with `api.binance.com` fallback; fetches 500+ 4H bars for zero-drift `EMA(200)`).
2. **`macd_monitor.py`** — Pure Python 3 standard-library CLI monitor (zero `pip install`):
   - Synthesizes and plays the exact same ascending BUY (`C5→E5→G5→C6`) and descending SELL (`A5→F5→D5→A4`) chimes:
     - **Windows:** built-in `winsound` (with PowerShell `Media.SoundPlayer` fallback) + native **Windows 10/11 Toast notification** (with tray balloon fallback) + UTF-8 console output safety.
     - **WSL (Windows Subsystem for Linux):** bridges automatically to Windows `powershell.exe` for both WAV audio and Windows Toast banners.
     - **macOS:** built-in `afplay` + `osascript` Notification Center banner.
     - **Linux:** `paplay`/`aplay`/`pw-play` + `notify-send`.
   - Built-in `--watch` mode wakes up 5 seconds after every 5-minute candle close (`:00:05`, `:05:05`, `:10:05`, ...) for agents or terminals without a native cron tool.
   - Optional `--ema-gate` (`--ema-fast 50 --ema-slow 200`) suppresses counter-trend BUY/SELL chimes using strictly causal completed 4H candles.
   - Deduplicates alerts on completed candles only and updates the embedded `liveData` snapshot (including closed `4H EMA` trend) inside `macd_8_states.html`.
3. **`PROMPT.txt`** — Copy-paste prompt instructing any coding agent to set up the 5-minute cron job (with automatic `--watch` / Windows Task Scheduler fallback if the agent has no built-in scheduler).

## Quick Test
**Windows (PowerShell / CMD):**
```powershell
python macd_monitor.py --test-buy
python macd_monitor.py --test-sell
python macd_monitor.py --watch --symbol BTCUSDT --tfs 4h,1h,15m,5m --buy S2,S3,S6 --sell S5,S7,S8 --ema-gate --html macd_8_states.html
```
*(If `python` isn't on PATH on Windows, use `py -3 macd_monitor.py ...`.)*

**macOS / Linux:**
```bash
python3 macd_monitor.py --test-buy
python3 macd_monitor.py --test-sell
python3 macd_monitor.py --watch --symbol BTCUSDT --tfs 4h,1h,15m,5m --buy S2,S3,S6 --sell S5,S7,S8 --ema-gate --html macd_8_states.html
```
