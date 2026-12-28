#!/usr/bin/env python3
"""
MACD 8-State Multi-TF Monitor with Ascending BUY / Descending SELL Chimes
and Native Desktop Notifications (macOS / Linux / Windows).

Zero external dependencies (Python 3 standard library only).
Read-only public Binance spot market data — zero API keys.
"""
import argparse
import datetime
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave

BINANCE_ENDPOINTS = [
    "https://data-api.binance.vision/api/v3/klines",
    "https://api.binance.com/api/v3/klines",
]

TF_ORDER = ["1d", "4h", "1h", "15m", "5m"]
TF_LABELS = {"1d": "1D", "4h": "4H", "1h": "1H", "15m": "15m", "5m": "5m"}

STATES = {
    ("-", "-", "+"): (1, "Downtrend exhausting"),
    ("-", "+", "+"): (2, "Early bullish reversal"),
    ("+", "+", "+"): (3, "Strong confirmed uptrend"),
    ("+", "+", "-"): (4, "Uptrend cooling"),
    ("+", "-", "-"): (5, "Pullback inside uptrend"),
    ("+", "-", "+"): (6, "Pullback exhausting"),
    ("-", "-", "-"): (7, "Strong confirmed downtrend"),
    ("-", "+", "-"): (8, "Fading bounce in downtrend"),
}

DEFAULT_TFS = ["4h", "1h", "15m", "5m"]
DEFAULT_BUY_STATES = {"S2", "S3", "S6"}
DEFAULT_SELL_STATES = {"S5", "S7", "S8"}


def synthesize_chime_wav(path: str, is_buy: bool) -> str:
    """Synthesize a crisp harmonic bell chime (ascending for BUY, descending for SELL)."""
    if os.path.exists(path) and os.path.getsize(path) > 4096:
        return path

    sr = 44100
    if is_buy:
        # Bright ascending major arpeggio: C5 -> E5 -> G5 -> C6
        notes = [(523.25, 0.00, 0.42), (659.25, 0.14, 0.44), (783.99, 0.28, 0.48), (1046.50, 0.44, 0.78)]
        total_dur = 1.30
    else:
        # Deep descending warning chime: A5 -> F5 -> D5 -> A4
        notes = [(880.00, 0.00, 0.36), (698.46, 0.16, 0.38), (587.33, 0.32, 0.42), (440.00, 0.50, 0.80)]
        total_dur = 1.35

    n_samples = int(sr * total_dur)
    buf = [0.0] * n_samples
    for freq, start_s, dur_s in notes:
        start_i = int(start_s * sr)
        dur_i = int(dur_s * sr)
        for j in range(dur_i):
            idx = start_i + j
            if idx >= n_samples:
                break
            t = j / sr
            attack = min(1.0, t / 0.012)
            decay = math.exp(-t * (4.2 if is_buy else 3.6))
            env = attack * decay
            # Fundamental + soft 2nd & 3rd bell overtones
            sample = (
                0.68 * math.sin(2.0 * math.pi * freq * t)
                + 0.22 * math.sin(2.0 * math.pi * freq * 2.0 * t) * math.exp(-t * 2.5)
                + 0.10 * math.sin(2.0 * math.pi * freq * 3.0 * t) * math.exp(-t * 5.0)
            )
            buf[idx] += sample * env * 0.52

    peak = max((abs(x) for x in buf), default=1.0)
    scale = 0.88 / max(peak, 1e-6)
    pcm = bytearray()
    for x in buf:
        val = max(-1.0, min(1.0, x * scale))
        pcm += struct.pack("<h", int(val * 32767))

    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(pcm))
    return path


def is_wsl() -> bool:
    return platform.system() == "Linux" and "microsoft" in platform.release().lower()


def _windows_powershell_cmd():
    for exe in ("powershell", "powershell.exe", "pwsh", "pwsh.exe"):
        found = shutil.which(exe)
        if found:
            return found
    return None


def _run_windows_toast(title: str, subtitle: str, body: str) -> bool:
    """Show a native Windows 10/11 notification (WinRT Toast with NotifyIcon balloon fallback)."""
    ps = _windows_powershell_cmd()
    if not ps:
        return False
    ps_script = r"""
$ErrorActionPreference = 'Stop'
$t = $env:MACD_NOTIF_TITLE
$s = $env:MACD_NOTIF_SUBTITLE
$b = $env:MACD_NOTIF_BODY
try {
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $e = [System.Security.SecurityElement]
    $xmlStr = "<toast><visual><binding template='ToastGeneric'><text>$($e::Escape($t))</text><text>$($e::Escape($s))</text><text>$($e::Escape($b))</text></binding></visual><audio silent='true'/></toast>"
    $doc = New-Object Windows.Data.Xml.Dom.XmlDocument
    $doc.LoadXml($xmlStr)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
    $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    $ni = New-Object System.Windows.Forms.NotifyIcon
    $ni.Icon = [System.Drawing.SystemIcons]::Information
    $ni.BalloonTipTitle = $t
    $ni.BalloonTipText = "$s`n$b"
    $ni.Visible = $true
    $ni.ShowBalloonTip(6000)
    Start-Sleep -Milliseconds 1500
    $ni.Dispose()
}
"""
    env = os.environ.copy()
    env["MACD_NOTIF_TITLE"] = title
    env["MACD_NOTIF_SUBTITLE"] = subtitle
    env["MACD_NOTIF_BODY"] = body
    try:
        r = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_script],
            env=env,
            capture_output=True,
            timeout=10,
            check=False,
        )
        return r.returncode == 0
    except Exception:
        return False


def play_chime(is_buy: bool) -> bool:
    """Play the BUY or SELL chime on macOS, Windows, WSL, or Linux."""
    fname = "macd8state_buy_chime.wav" if is_buy else "macd8state_sell_chime.wav"
    wav_path = synthesize_chime_wav(os.path.join(tempfile.gettempdir(), fname), is_buy)
    sys_name = platform.system()

    try:
        if sys_name == "Darwin" and shutil.which("afplay"):
            subprocess.run(["afplay", wav_path], check=False, timeout=5)
            return True
        if sys_name == "Windows":
            try:
                import winsound  # type: ignore
                winsound.PlaySound(wav_path, winsound.SND_FILENAME)
                return True
            except Exception:
                ps = _windows_powershell_cmd()
                if ps:
                    env = os.environ.copy()
                    env["MACD_WAV_PATH"] = wav_path
                    subprocess.run(
                        [ps, "-NoProfile", "-NonInteractive", "-Command", "(New-Object Media.SoundPlayer $env:MACD_WAV_PATH).PlaySync()"],
                        env=env,
                        check=False,
                        timeout=6,
                    )
                    return True
        if is_wsl():
            ps = _windows_powershell_cmd()
            if ps and shutil.which("wslpath"):
                win_path = subprocess.check_output(["wslpath", "-w", wav_path], text=True).strip()
                env = os.environ.copy()
                env["MACD_WAV_PATH"] = win_path
                subprocess.run(
                    [ps, "-NoProfile", "-NonInteractive", "-Command", "(New-Object Media.SoundPlayer $env:MACD_WAV_PATH).PlaySync()"],
                    env=env,
                    check=False,
                    timeout=6,
                )
                return True
        if sys_name == "Linux":
            for player in ("paplay", "aplay", "pw-play"):
                if shutil.which(player):
                    subprocess.run([player, wav_path], check=False, timeout=5)
                    return True
    except Exception:
        pass

    # Fallback terminal bell
    sys.stdout.write("\a")
    sys.stdout.flush()
    return False


def send_desktop_notification(title: str, subtitle: str, body: str) -> bool:
    """Send a native OS desktop notification banner (macOS / Windows / WSL / Linux)."""
    sys_name = platform.system()
    try:
        if sys_name == "Darwin" and shutil.which("osascript"):
            def esc(s: str) -> str:
                return s.replace("\\", "\\\\").replace('"', '\\"')
            script = (
                f'display notification "{esc(body)}" '
                f'with title "{esc(title)}" subtitle "{esc(subtitle)}"'
            )
            subprocess.run(["osascript", "-e", script], check=False, timeout=5)
            return True
        if sys_name == "Windows" or is_wsl():
            return _run_windows_toast(title, subtitle, body)
        if sys_name == "Linux" and shutil.which("notify-send"):
            subprocess.run(["notify-send", "-u", "critical", title, f"{subtitle}\n{body}"], check=False, timeout=5)
            return True
    except Exception:
        pass
    return False


def fetch_klines(symbol: str, interval: str, limit: int = 250):
    last_err = None
    for base in BINANCE_ENDPOINTS:
        url = f"{base}?symbol={symbol}&interval={interval}&limit={limit}"
        req = urllib.request.Request(url, headers={"User-Agent": "MACD8StateMonitor/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            last_err = e
    raise RuntimeError(f"Failed fetching {symbol} {interval}: {last_err}")


def ema(vals, p):
    k = 2.0 / (p + 1.0)
    out = [None] * len(vals)
    prev = sum(vals[:p]) / p
    out[p - 1] = prev
    for i in range(p, len(vals)):
        prev = vals[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def compute_series(klines):
    closes = [float(k[4]) for k in klines]
    highs = [float(k[2]) for k in klines]
    lows = [float(k[3]) for k in klines]
    ef, es = ema(closes, 12), ema(closes, 26)
    m = [None if (f is None or s is None) else f - s for f, s in zip(ef, es)]
    idx = next(i for i, v in enumerate(m) if v is not None)
    s = [None] * idx + ema(m[idx:], 9)
    h = [None if (a is None or b is None) else a - b for a, b in zip(m, s)]

    pts = []
    for i in range(2, len(klines)):
        if s[i] is None or h[i] is None or h[i - 1] is None:
            continue
        dh = h[i] - h[i - 1]
        code = ("+" if s[i] >= 0 else "-", "+" if h[i] >= 0 else "-", "+" if dh >= 0 else "-")
        st_num, st_name = STATES[code]
        pts.append({
            "open_ms": int(klines[i][0]),
            "close_ms": int(klines[i][6]),
            "c": closes[i],
            "h_px": highs[i],
            "l_px": lows[i],
            "s": s[i],
            "h": h[i],
            "dh": dh,
            "code": "".join(code),
            "state": f"S{st_num}",
            "state_id": st_num,
            "name": st_name,
        })
    return pts


def latest_closed_at(series, boundary_ms):
    best = None
    for p in series:
        if p["close_ms"] + 1 <= boundary_ms:
            best = p
        else:
            break
    return best


def sanitize_ema_periods(fast_p: int, slow_p: int):
    f = max(5, min(399, int(fast_p)))
    s = max(f + 1, min(400, int(slow_p)))
    return f, s


def compute_ema_trend_series(klines, fast_p: int = 50, slow_p: int = 200):
    f_p, s_p = sanitize_ema_periods(fast_p, slow_p)
    if len(klines) < s_p:
        return []
    closes = [float(k[4]) for k in klines]
    ef = ema(closes, f_p)
    es = ema(closes, s_p)
    out = []
    last_idx = len(klines) - 1
    for i, k in enumerate(klines):
        if ef[i] is None or es[i] is None:
            continue
        fv, sv = ef[i], es[i]
        bias = "BULLISH" if fv > sv else ("BEARISH" if fv < sv else "UNAVAILABLE")
        bias_label = "LONG-ONLY" if bias == "BULLISH" else ("SHORT-ONLY" if bias == "BEARISH" else "UNAVAILABLE")
        spread_pct = ((fv - sv) / sv) * 100.0 if sv != 0 else 0.0
        out.append({
            "fastPeriod": f_p,
            "slowPeriod": s_p,
            "emaFast": round(fv, 4),
            "emaSlow": round(sv, 4),
            "spreadPct": round(spread_pct, 4),
            "bias": bias,
            "biasLabel": bias_label,
            "close_ms": int(k[6]),
            "closeMs": int(k[6]),
            "is_forming": (i == last_idx),
        })
    return out


def eval_alignment(states_by_tf, selected_tfs, buy_states, sell_states, ema_gate: bool = False, ema_trend=None):
    ordered = [(tf, states_by_tf[tf]) for tf in selected_tfs if tf in states_by_tf]
    total = len(ordered)
    buys = sum(1 for _, st in ordered if st in buy_states)
    sells = sum(1 for _, st in ordered if st in sell_states)
    if total > 0 and buy_states and buys == total:
        raw_align = "ALL_BUY"
    elif total > 0 and sell_states and sells == total:
        raw_align = "ALL_SELL"
    else:
        raw_align = "NONE"

    align = raw_align
    blocked = False
    if ema_gate and raw_align != "NONE":
        bias = ema_trend["bias"] if ema_trend else "UNAVAILABLE"
        allowed = (raw_align == "ALL_BUY" and bias == "BULLISH") or (raw_align == "ALL_SELL" and bias == "BEARISH")
        if not allowed:
            align = "NONE"
            blocked = True

    summary = " · ".join(f"{TF_LABELS[tf]}:{st}" for tf, st in ordered)
    return {
        "alignment": align,
        "raw_alignment": raw_align,
        "blocked_by_ema_gate": blocked,
        "ema_gate_enabled": ema_gate,
        "ema_trend": ema_trend,
        "buy_count": buys,
        "sell_count": sells,
        "total": total,
        "summary": summary,
    }


def load_state(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(path: str, data: dict) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def update_html_snapshot(
    html_path: str,
    symbol: str,
    series_by_tf: dict,
    local_now: datetime.datetime,
    closed_ema_4h=None,
) -> bool:
    """Update the embedded liveData JSON block inside macd_8_states.html for offline/sandbox viewers."""
    if not os.path.exists(html_path):
        return False
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    latest_5m_c = series_by_tf["5m"][-2]
    boundary_ms = latest_5m_c["close_ms"] + 1
    tfs_obj = {}
    for tf in TF_ORDER:
        label = TF_LABELS[tf]
        f_pt = series_by_tf[tf][-1]
        c_pt = latest_5m_c if tf == "5m" else (latest_closed_at(series_by_tf[tf], boundary_ms) or series_by_tf[tf][-2])
        tfs_obj[label] = {
            "stateId": f_pt["state_id"],
            "S": round(f_pt["s"], 2),
            "H": round(f_pt["h"], 2),
            "dH": round(f_pt["dh"], 2),
            "closedStateId": c_pt["state_id"],
            "closedS": round(c_pt["s"], 2),
            "closedH": round(c_pt["h"], 2),
            "closedDH": round(c_pt["dh"], 2),
        }

    tz_name = local_now.tzname() or "Local"
    payload = {
        "symbol": symbol,
        "price": round(series_by_tf["5m"][-1]["c"], 4),
        "updated": f"{local_now.strftime('%H:%M:%S')} {tz_name} (agent)",
        "tfs": tfs_obj,
    }
    if closed_ema_4h is not None:
        payload["ema4h"] = {
            "fastPeriod": closed_ema_4h["fastPeriod"],
            "slowPeriod": closed_ema_4h["slowPeriod"],
            "emaFast": closed_ema_4h["emaFast"],
            "emaSlow": closed_ema_4h["emaSlow"],
            "spreadPct": closed_ema_4h["spreadPct"],
            "bias": closed_ema_4h["bias"],
            "biasLabel": closed_ema_4h["biasLabel"],
            "closeMs": closed_ema_4h["closeMs"],
        }
    replacement = f"/* LIVE_DATA_START */\n    let liveData = {json.dumps(payload, indent=6)};\n    /* LIVE_DATA_END */"
    pattern = re.compile(r"/\* LIVE_DATA_START \*/.*?/\* LIVE_DATA_END \*/", re.DOTALL)
    if not pattern.search(html):
        return False
    new_html = pattern.sub(replacement, html, count=1)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(new_html)
    return True


def parse_csv_states(raw: str) -> set:
    if not raw.strip():
        return set()
    return {tok.strip().upper() for tok in raw.split(",") if tok.strip().upper() in {f"S{i}" for i in range(1, 9)}}


def parse_csv_tfs(raw: str) -> list:
    chosen = [tok.strip().lower() for tok in raw.split(",") if tok.strip().lower() in TF_ORDER]
    ordered = [tf for tf in TF_ORDER if tf in chosen]
    return ordered or DEFAULT_TFS


def next_boundary_sleep_sec(interval_min: int = 5, buffer_sec: int = 5) -> float:
    period = max(1, interval_min) * 60
    now = time.time()
    next_ts = (int(now // period) + 1) * period + buffer_sec
    return max(1.0, next_ts - now)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="MACD 8-State Multi-TF Alignment Monitor with Chimes")
    parser.add_argument("--symbol", default="BTCUSDT", help="Binance Spot symbol (default: BTCUSDT)")
    parser.add_argument("--tfs", default="4h,1h,15m,5m", help="Comma-separated timeframes (1d,4h,1h,15m,5m)")
    parser.add_argument("--buy", default="S2,S3,S6", help="Comma-separated BUY candidate states (S1..S8)")
    parser.add_argument("--sell", default="S5,S7,S8", help="Comma-separated SELL candidate states (S1..S8)")
    parser.add_argument("--ema-gate", action="store_true", help="Enable optional 4H EMA(fast/slow) macro trend gate")
    parser.add_argument("--ema-fast", type=int, default=50, help="4H EMA gate fast period (default: 50)")
    parser.add_argument("--ema-slow", type=int, default=200, help="4H EMA gate slow period (default: 200)")
    parser.add_argument("--include-forming", action="store_true", help="Also chime if forming candles align")
    parser.add_argument("--html", default="", help="Optional path to macd_8_states.html to refresh embedded snapshot")
    parser.add_argument("--watch", action="store_true", help="Run continuously, waking 5s after each candle close")
    parser.add_argument("--interval-min", type=int, default=5, help="Watch check interval in minutes (default: 5)")
    parser.add_argument("--no-sound", action="store_true", help="Disable audio chime")
    parser.add_argument("--no-notify", action="store_true", help="Disable OS desktop notification")
    parser.add_argument("--test-buy", action="store_true", help="Test ascending BUY chime + desktop notification")
    parser.add_argument("--test-sell", action="store_true", help="Test descending SELL chime + desktop notification")
    args = parser.parse_args()

    symbol = args.symbol.strip().upper()
    selected_tfs = parse_csv_tfs(args.tfs)
    buy_states = parse_csv_states(args.buy)
    sell_states = parse_csv_states(args.sell)
    args.ema_fast, args.ema_slow = sanitize_ema_periods(args.ema_fast, args.ema_slow)

    if args.test_buy or args.test_sell:
        is_buy = args.test_buy
        kind = "ALL-4 BUY" if is_buy else "ALL-4 SELL"
        title = f"Test · {kind} ALIGNED · {symbol}"
        subtitle = "Ascending BUY chime" if is_buy else "Descending SELL chime"
        body = "4H:S2 · 1H:S6 · 15m:S2 · 5m:S3" if is_buy else "4H:S5 · 1H:S7 · 15m:S7 · 5m:S7"
        if not args.no_notify:
            send_desktop_notification(title, subtitle, body)
        if not args.no_sound:
            play_chime(is_buy)
        print(f"TEST_SENT: {title} | {body}")
        return

    if not args.watch:
        run_once(args, symbol, selected_tfs, buy_states, sell_states)
        return

    gate_info = f" | 4H EMA({args.ema_fast}/{args.ema_slow}) gate=ON" if args.ema_gate else ""
    print(f"WATCH_MODE: checking {symbol} every {args.interval_min}m (+5s after candle close){gate_info}. Press Ctrl+C to stop.", flush=True)
    while True:
        try:
            run_once(args, symbol, selected_tfs, buy_states, sell_states)
        except KeyboardInterrupt:
            print("\nWATCH_STOPPED", flush=True)
            return
        except Exception as e:
            print(f"CHECK_ERROR: {e}", flush=True)
        sleep_s = next_boundary_sleep_sec(args.interval_min, buffer_sec=5)
        next_dt = datetime.datetime.now().astimezone() + datetime.timedelta(seconds=sleep_s)
        print(f"--- Next check at {next_dt.strftime('%H:%M:%S')} (sleeping {int(sleep_s)}s) ---", flush=True)
        try:
            time.sleep(sleep_s)
        except KeyboardInterrupt:
            print("\nWATCH_STOPPED", flush=True)
            return


def run_once(args, symbol: str, selected_tfs: list, buy_states: set, sell_states: set):
    local_now = datetime.datetime.now().astimezone()
    tz_label = local_now.tzname() or "Local"
    print(f"{symbol} Binance Spot | {local_now.strftime('%Y-%m-%d %H:%M:%S')} {tz_label}")

    h4_limit = min(1000, max(500, args.ema_slow + 250))
    klines_by_tf = {tf: fetch_klines(symbol, tf, h4_limit if tf == "4h" else 250) for tf in TF_ORDER}
    series_by_tf = {tf: compute_series(klines_by_tf[tf]) for tf in TF_ORDER}

    completed_5m = series_by_tf["5m"][:-1]
    latest_5m = completed_5m[-1]
    latest_close_ms = latest_5m["close_ms"]
    closed_boundary_ms = latest_close_ms + 1

    ema_series_4h = compute_ema_trend_series(klines_by_tf["4h"], args.ema_fast, args.ema_slow)
    completed_ema_4h = [p for p in ema_series_4h if not p["is_forming"]]
    closed_ema_4h = latest_closed_at(completed_ema_4h, closed_boundary_ms) if completed_ema_4h else None
    forming_ema_4h = ema_series_4h[-1] if ema_series_4h else None

    closed_pts = {}
    for tf in TF_ORDER:
        if tf == "5m":
            closed_pts[tf] = latest_5m
        else:
            closed_pts[tf] = latest_closed_at(series_by_tf[tf], closed_boundary_ms) or series_by_tf[tf][-2]

    for tf in TF_ORDER:
        c = closed_pts[tf]
        f = series_by_tf[tf][-1]
        c_ts = datetime.datetime.fromtimestamp(c["open_ms"] / 1000).astimezone().strftime("%m-%d %H:%M")
        f_ts = datetime.datetime.fromtimestamp(f["open_ms"] / 1000).astimezone().strftime("%m-%d %H:%M")
        print(
            f"{tf:>3} | CLOSED  {c_ts} C={c['c']:9.2f} | S={c['s']:8.2f} H={c['h']:7.2f} dH={c['dh']:+7.2f} | {c['state']}({c['code']}) {c['name']}"
        )
        print(
            f"    | FORMING {f_ts} C={f['c']:9.2f} (H={f['h_px']:.2f} L={f['l_px']:.2f}) | S={f['s']:8.2f} H={f['h']:7.2f} dH={f['dh']:+7.2f} | {f['state']}({f['code']}) {f['name']}"
        )

    live_px = series_by_tf["5m"][-1]["c"]
    closed_px = latest_5m["c"]
    closed_map = {tf: closed_pts[tf]["state"] for tf in TF_ORDER}
    forming_map = {tf: series_by_tf[tf][-1]["state"] for tf in TF_ORDER}
    closed_res = eval_alignment(
        closed_map, selected_tfs, buy_states, sell_states,
        ema_gate=args.ema_gate, ema_trend=closed_ema_4h,
    )
    forming_res = eval_alignment(
        forming_map, selected_tfs, buy_states, sell_states,
        ema_gate=args.ema_gate, ema_trend=(closed_ema_4h or forming_ema_4h),
    )

    if closed_ema_4h is not None:
        ema_ts = datetime.datetime.fromtimestamp((closed_ema_4h["close_ms"] + 1) / 1000).astimezone().strftime("%m-%d %H:%M %Z")
        gate_state = (
            "OFF (info)" if not args.ema_gate else
            ("BLOCKED" if closed_res["blocked_by_ema_gate"] else
             ("PASS" if closed_res["alignment"] != "NONE" else "ACTIVE"))
        )
        print(
            f"4H EMA({closed_ema_4h['fastPeriod']}/{closed_ema_4h['slowPeriod']}) GATE [{gate_state}]: "
            f"{closed_ema_4h['biasLabel']} ({closed_ema_4h['spreadPct']:+.2f}% | "
            f"EMA{closed_ema_4h['fastPeriod']}={closed_ema_4h['emaFast']:,.2f} vs "
            f"EMA{closed_ema_4h['slowPeriod']}={closed_ema_4h['emaSlow']:,.2f} | closed {ema_ts})"
        )
    else:
        print(f"4H EMA({args.ema_fast}/{args.ema_slow}) GATE [{'WAITING' if args.ema_gate else 'OFF'}]: insufficient 4H history")

    # Deduplicated state: ONLY trigger when the LATEST completed 5m candle is actively aligned (and passes EMA gate if ON)
    state_file = os.path.join(tempfile.gettempdir(), f"macd8state_agent_{symbol}.json")
    st = load_state(state_file)
    last_checked_ms = int(st.get("last_checked_5m_ms", 0))
    last_align = st.get("last_alignment", "NONE")
    last_alerted_ms = int(st.get("last_alerted_ms", 0))

    triggered = None
    triggered_ms = 0
    is_forming_trigger = False

    if closed_res["alignment"] != "NONE" and latest_close_ms > last_alerted_ms:
        if last_checked_ms <= 0:
            if closed_res["alignment"] != last_align:
                triggered = closed_res
                triggered_ms = latest_close_ms
        else:
            unchecked = [b for b in completed_5m if b["close_ms"] > last_checked_ms]
            if not unchecked:
                if closed_res["alignment"] != last_align:
                    triggered = closed_res
                    triggered_ms = latest_close_ms
            else:
                prev = last_align
                saw_fresh_entry = False
                for bar in unchecked:
                    b_ms = bar["close_ms"] + 1
                    snap = {}
                    ok = True
                    for tf in selected_tfs:
                        if tf == "5m":
                            snap[tf] = bar["state"]
                        else:
                            pt = latest_closed_at(series_by_tf[tf], b_ms)
                            if pt is None:
                                ok = False
                                break
                            snap[tf] = pt["state"]
                    if not ok:
                        continue
                    ema_at = latest_closed_at(completed_ema_4h, b_ms) if completed_ema_4h else None
                    r = eval_alignment(
                        snap, selected_tfs, buy_states, sell_states,
                        ema_gate=args.ema_gate, ema_trend=ema_at,
                    )
                    if r["alignment"] == closed_res["alignment"] and prev != closed_res["alignment"]:
                        saw_fresh_entry = True
                    prev = r["alignment"]
                if saw_fresh_entry:
                    triggered = closed_res
                    triggered_ms = latest_close_ms

    if triggered is None and args.include_forming and closed_res["alignment"] == "NONE" and forming_res["alignment"] != "NONE":
        now_ms = int(local_now.timestamp() * 1000)
        if now_ms - int(st.get("last_forming_alert_ms", 0)) >= 5 * 60_000:
            triggered = forming_res
            triggered_ms = now_ms
            is_forming_trigger = True

    buy_lbl = "/".join(sorted(buy_states)) or "none"
    sell_lbl = "/".join(sorted(sell_states)) or "none"
    n = closed_res["total"]
    closed_tag = (
        f"BLOCKED({closed_res['raw_alignment']})" if closed_res["blocked_by_ema_gate"] else closed_res["alignment"]
    )
    print(
        f"ALIGNMENT ({n}-TF): CLOSED={closed_tag} ({closed_res['buy_count']}/{n} BUY [{buy_lbl}], "
        f"{closed_res['sell_count']}/{n} SELL [{sell_lbl}] | {closed_res['summary']}) | "
        f"FORMING={forming_res['alignment']} ({forming_res['summary']})"
    )

    if triggered is not None:
        is_buy = triggered["alignment"] == "ALL_BUY"
        tag = f"ALL-{n} BUY" if is_buy else f"ALL-{n} SELL"
        if is_forming_trigger:
            title = f"Forming · {tag} · {symbol} (${live_px:,.2f})"
            subtitle = f"Live forming bar ({n} TF, not yet closed)"
        else:
            c_time = datetime.datetime.fromtimestamp((triggered_ms + 1) / 1000).astimezone().strftime("%H:%M %Z")
            title = f"{tag} · {symbol} ${closed_px:,.2f} · {c_time}"
            subtitle = f"Closed {c_time} (${closed_px:,.2f} · Live ${live_px:,.2f})"
        gate_suffix = (
            f" · 4H EMA({closed_ema_4h['fastPeriod']}/{closed_ema_4h['slowPeriod']}) {closed_ema_4h['biasLabel']} ✓"
            if (args.ema_gate and closed_ema_4h is not None) else ""
        )
        body = f"{triggered['summary']} · {'BUY (' + buy_lbl + ')' if is_buy else 'SELL (' + sell_lbl + ')'}{gate_suffix}"

        notified = False if args.no_notify else send_desktop_notification(title, subtitle, body)
        chimed = False if args.no_sound else play_chime(is_buy)
        print(f"CHIME_ALERT_TRIGGERED: {title} | {body} | sound={chimed} notify={notified}")

        if is_forming_trigger:
            st["last_forming_alert_ms"] = triggered_ms
        else:
            st["last_alerted_ms"] = triggered_ms

    st["last_checked_5m_ms"] = latest_close_ms
    st["last_alignment"] = closed_res["alignment"]
    save_state(state_file, st)

    if args.html:
        updated = update_html_snapshot(args.html, symbol, series_by_tf, local_now, closed_ema_4h=closed_ema_4h)
        print(f"HTML_SNAPSHOT_UPDATED: {args.html} ({updated})")


if __name__ == "__main__":
    main()
