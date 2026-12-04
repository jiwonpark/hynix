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


def eval_alignment(states_by_tf, selected_tfs, buy_states, sell_states):
    ordered = [(tf, states_by_tf[tf]) for tf in selected_tfs if tf in states_by_tf]
    total = len(ordered)
    buys = sum(1 for _, st in ordered if st in buy_states)
    sells = sum(1 for _, st in ordered if st in sell_states)
    if total > 0 and buy_states and buys == total:
        align = "ALL_BUY"
    elif total > 0 and sell_states and sells == total:
        align = "ALL_SELL"
    else:
        align = "NONE"
    summary = " · ".join(f"{TF_LABELS[tf]}:{st}" for tf, st in ordered)
    return {
        "alignment": align,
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


def update_html_snapshot(html_path: str, symbol: str, series_by_tf: dict, local_now: datetime.datetime) -> bool:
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

    print(f"WATCH_MODE: checking {symbol} every {args.interval_min}m (+5s after candle close). Press Ctrl+C to stop.", flush=True)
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

    series_by_tf = {tf: compute_series(fetch_klines(symbol, tf, 250)) for tf in TF_ORDER}

    completed_5m = series_by_tf["5m"][:-1]
    latest_5m = completed_5m[-1]
    latest_close_ms = latest_5m["close_ms"]
    closed_boundary_ms = latest_close_ms + 1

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
    closed_res = eval_alignment(closed_map, selected_tfs, buy_states, sell_states)
    forming_res = eval_alignment(forming_map, selected_tfs, buy_states, sell_states)

    # Deduplicated state: ONLY trigger when the LATEST completed 5m candle is actively aligned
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
                    r = eval_alignment(snap, selected_tfs, buy_states, sell_states)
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
    print(
        f"ALIGNMENT ({n}-TF): CLOSED={closed_res['alignment']} ({closed_res['buy_count']}/{n} BUY [{buy_lbl}], "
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
        body = f"{triggered['summary']} · {'BUY (' + buy_lbl + ')' if is_buy else 'SELL (' + sell_lbl + ')'}"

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
        updated = update_html_snapshot(args.html, symbol, series_by_tf, local_now)
        print(f"HTML_SNAPSHOT_UPDATED: {args.html} ({updated})")


if __name__ == "__main__":
    main()
