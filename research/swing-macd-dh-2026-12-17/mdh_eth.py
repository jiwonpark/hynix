"""Track A: ETH single-asset MACD dH sign-change replay (matches swing-ma-crosses ledger)."""
import array
import base64
import ctypes as ct
import datetime as dt
import gzip
import json
import os
import sys
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ["STUDY_ROOT"])

lib = ct.CDLL(str(BASE / "dh_macd.so")).macd_dh
lib.argtypes = [ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p]
lib.restype = None

ref_lib = ct.CDLL(str(STUDY_ROOT / "swing-defaults" / "macd.so")).macd
ref_lib.argtypes = [ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_void_p]
ref_lib.restype = None


def calc_macd(closes_f8):
    arr = np.ascontiguousarray(closes_f8, dtype="f8")
    n = len(arr)
    st = np.zeros(n, "i1")
    om = np.zeros(n, "f8")
    os_ = np.zeros(n, "f8")
    oh = np.zeros(n, "f8")
    odh = np.zeros(n, "f8")
    lib(arr.ctypes.data, n, st.ctypes.data, om.ctypes.data, os_.ctypes.data, oh.ctypes.data, odh.ctypes.data)
    return st, om, os_, oh, odh


def persistent_sign(x, start_idx=248):
    signs = np.zeros(len(x), "i1")
    s = np.sign(x[start_idx:]).astype("i1")
    loc = np.maximum.accumulate(np.where(s != 0, np.arange(len(s)), -1))
    signs[start_idx:] = np.where(loc < 0, 0, s[loc])
    return signs


def rule_votes(h, dh, start_idx=248):
    """Return persistent position-independent signal series (-1/0/+1) for 3 rules."""
    v_dh = persistent_sign(dh, start_idx)
    v_hz = persistent_sign(h, start_idx)
    # dh_turn: flip to +1 when dh crosses up AND h < 0; flip to -1 when dh crosses down AND h > 0
    v_turn = np.zeros(len(h), "i1")
    cur = 0
    prev_dh = 0
    for i in range(start_idx, len(h)):
        d = int(v_dh[i])
        if prev_dh != 0 and d != 0 and d != prev_dh:
            if d > 0 and h[i] < 0.0:
                cur = 1
            elif d < 0 and h[i] > 0.0:
                cur = -1
        v_turn[i] = cur
        if d != 0:
            prev_dh = d
    return {"dh": v_dh, "hzero": v_hz, "dh_turn": v_turn}


def unpack(code, kind="i"):
    a = array.array(kind)
    a.frombytes(base64.b64decode(code))
    if sys.byteorder == "big":
        a.byteswap()
    return a


def simulate_eth(db, perp, opens, sizes, events, days, trace_trades=False):
    """Exact replica of swing-ma-crosses/check.py single-sleeve Reverse ledger."""
    end = db["minutes"]
    bars = db["frames"][0]
    start = end - days * 1440
    tape = {}
    gc = dc = 0
    for m, d in events:
        if m < start:
            continue
        if d > 0:
            gc += 1
        else:
            dc += 1
        if m < end:
            tape[m] = d
    funding = {m: r for m, r in db["carry"] if start <= m < end}
    cash = high = 1000.0
    dd = paid = fees = fund = 0.0
    held = gross = 0
    pos = None  # (h_thousandths, entry_px, paid_at_entry, entry_m)
    nl = ns = nc = win = blocked = 0
    won = [0, 0]
    closed = [0, 0]
    net = [0.0, 0.0]
    trades = [] if trace_trades else None

    def mark(price):
        nonlocal high, dd
        eq = cash + held * price / 1000.0
        if eq > high:
            high = eq
        cur_dd = 100.0 * (eq / high - 1.0)
        if cur_dd < dd:
            dd = cur_dd
        return eq

    t0 = bars["t0"]
    for m in range(start, end + 1, 5):
        eq = mark(perp[(m - t0) // 5] / 100.0)
        if m in funding:
            r = funding[m]
            paid += r
            cash -= held * r / 1000.0
            fund -= held * r / 1000.0
        d = tape.get(m)
        if d is None or opens[m // 5] == 0:
            continue
        price = opens[m // 5] / 100.0
        if pos is not None:
            h, entry, cost, em = pos
            if h * d < 0:
                pos = None
                nc += 1
                pnl = h * (price - entry - paid + cost) / 1000.0 - abs(h) * (price + entry) * 0.0005 / 1000.0
                if pnl > 0:
                    win += 1
                side_i = int(h < 0)
                closed[side_i] += 1
                won[side_i] += int(pnl > 0)
                net[side_i] += pnl
                held -= h
                gross -= abs(h)
                fee = abs(h) * price * 0.0005 / 1000.0
                cash += h * price / 1000.0 - fee
                fees += fee
                mark(price)
                if trace_trades:
                    trades.append([em, m, 1 if h > 0 else -1, round(entry, 2), round(price, 2), round(pnl, 4)])
            else:
                continue
        size = sizes[2 * (m // 5)]
        fee = size * price * 0.0005 / 1000.0
        if size < sizes[2 * (m // 5) + 1] or (gross + size) * price / 1000.0 > 5.0 * (cash + held * price / 1000.0 - fee):
            blocked += 1
            continue
        if d > 0:
            nl += 1
        else:
            ns += 1
        h = size * d
        pos = (h, price, paid, m)
        cash -= h * price / 1000.0 + fee
        fees += fee
        gross += size
        held += h
        mark(price)

    final_px = perp[(end - t0) // 5] / 100.0
    if pos is not None:
        h, entry, cost, em = pos
        pnl_open = h * (final_px - entry - paid + cost) / 1000.0 - abs(h) * entry * 0.0005 / 1000.0
        net[int(h < 0)] += pnl_open
        if trace_trades:
            trades.append([em, end, 1 if h > 0 else -1, round(entry, 2), round(final_px, 2), round(pnl_open, 4), 1])
    assert abs(sum(net) + 1000.0 - eq) < 1e-6 and sum(closed) == nc and sum(won) == win
    return {
        "signals_up": gc, "signals_dn": dc, "long_entries": nl, "short_entries": ns,
        "closed": nc, "open": int(pos is not None), "ending": eq, "net_pct": (eq / 1000.0 - 1.0) * 100.0,
        "max_dd": dd, "win_rate": (100.0 * win / nc) if nc else 0.0,
        "long_net": net[0], "short_net": net[1], "fees": fees, "funding": fund, "blocked": blocked,
    }, trades


def main():
    db = json.load(gzip.open(STUDY_ROOT / "swing-ma-crosses" / "inputs.gz"))
    perp = unpack(db["frames"][0]["prices"])[7::8]
    opens = unpack(db["order"])
    sizes = unpack(db["sizes"], "B")
    end = db["minutes"]

    rows = []
    replay_bundle = {"base_min": db["base"], "end_min": end, "frames": {}, "trades": {}, "signals": {}}

    for f in db["frames"]:
        tf = f["tf"]
        step = f["step"]
        prices = unpack(f["prices"])
        n_bars = len(prices) // 8
        for j, feed in enumerate(["spot", "perp"]):
            warm_int = f["warm"][j]
            close_int = prices[3 + 4 * j :: 8].tolist()
            all_closes = np.array(warm_int + close_int, dtype="f8") / 100.0
            origin = f["t0"] - len(warm_int) * step

            st, om, os_, oh, odh = calc_macd(all_closes)
            # Cross-check exact state against swing-defaults/macd.so
            ref_st = np.zeros(len(all_closes), "i1")
            ref_cr = np.zeros(len(all_closes), "i1")
            ref_lib(all_closes.ctypes.data, len(all_closes), ref_st.ctypes.data, ref_cr.ctypes.data)
            np.testing.assert_array_equal(st, ref_st)

            # Truncation causality check at midpoint
            cut = len(all_closes) // 2
            st_c, _, _, oh_c, odh_c = calc_macd(all_closes[: cut + 1])
            np.testing.assert_array_equal(st_c, st[: cut + 1])
            np.testing.assert_array_equal(oh_c, oh[: cut + 1])
            np.testing.assert_array_equal(odh_c, odh[: cut + 1])

            votes = rule_votes(oh, odh, 248)
            for rname, v in votes.items():
                events = []
                prev = 0
                for i in range(248, len(v)):
                    cur = int(v[i])
                    m = origin + i * step
                    if m >= 0 and prev != 0 and cur != 0 and cur != prev:
                        events.append((m, cur))
                    elif rname == "dh_turn" and m >= 0 and prev == 0 and cur != 0:
                        events.append((m, cur))
                    if cur != 0:
                        prev = cur

                for days in [30, 90, 365, 700]:
                    save_tr = (feed == "spot" and tf in ("15m", "1h", "4h", "1D") and days == 365) or (
                        feed == "perp" and tf in ("1h", "4h", "1D") and days == 365
                    )
                    res, tr = simulate_eth(db, perp, opens, sizes, events, days, trace_trades=save_tr)
                    rows.append({"feed": feed, "tf": tf, "rule": rname, "days": days, **res})
                    if save_tr:
                        key = f"{feed}_{tf}_{rname}"
                        replay_bundle["trades"][key] = tr
                        start_365 = end - 365 * 1440
                        replay_bundle["signals"][key] = [[m, d] for m, d in events if m >= start_365]

            # Save OHLC + MACD (h, dh) for 365d interactive replay (1h, 4h, 1D; skip 5m/15m to keep HTML nimble)
            if tf in ("1h", "4h", "1D"):
                start_365 = end - 365 * 1440
                o_arr = prices[0 + 4 * j :: 8]
                h_arr = prices[1 + 4 * j :: 8]
                l_arr = prices[2 + 4 * j :: 8]
                c_arr = prices[3 + 4 * j :: 8]
                wlen = len(warm_int)
                ts_list, o_l, h_l, l_l, c_l, hist_l, dh_l = [], [], [], [], [], [], []
                for bi in range(n_bars):
                    m = f["t0"] + bi * step
                    if m < start_365:
                        continue
                    ii = wlen + bi
                    ts_list.append(m)
                    o_l.append(round(o_arr[bi] / 100.0, 2))
                    h_l.append(round(h_arr[bi] / 100.0, 2))
                    l_l.append(round(l_arr[bi] / 100.0, 2))
                    c_l.append(round(c_arr[bi] / 100.0, 2))
                    hist_l.append(round(float(oh[ii]), 4))
                    dh_l.append(round(float(odh[ii]), 4))
                replay_bundle["frames"][f"{feed}_{tf}"] = {
                    "t": ts_list, "o": o_l, "h": h_l, "l": l_l, "c": c_l, "hist": hist_l, "dh": dh_l
                }
        print(f"ETH {tf} done (macd.so state match + truncation OK)", flush=True)

    df = pd.DataFrame(rows)
    df.to_csv(BASE / "eth_results.csv", index=False)
    raw_json = json.dumps(replay_bundle, separators=(",", ":")).encode("utf-8")
    (BASE / "eth_replay_data.json.gz").write_bytes(gzip.compress(raw_json, compresslevel=6, mtime=0))
    print(f"Saved {len(df)} ETH accounts to eth_results.csv", flush=True)

    print("\n=== ETH Spot 365d summary ===")
    s365 = df[(df.feed == "spot") & (df.days == 365)]
    print(s365[["tf", "rule", "signals_up", "signals_dn", "closed", "win_rate", "net_pct", "max_dd", "fees", "long_net", "short_net"]].round(2).to_string(index=False))

    print("\n=== ETH Perp 365d summary ===")
    p365 = df[(df.feed == "perp") & (df.days == 365)]
    print(p365[["tf", "rule", "signals_up", "signals_dn", "closed", "win_rate", "net_pct", "max_dd", "fees", "long_net", "short_net"]].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
