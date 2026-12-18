"""Build self-contained Oracle-vs-Strategy interactive replay.html for Iteration 4."""
import base64
import gzip
import json
import re
import sys
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
ITER1 = BASE.parent / "swing-oracle-iter1-2026-12-18"
sys.path.insert(0, str(BASE))
import soi4_run as soi4

soi = soi4.soi
s = soi.s

bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()

z_rec = None; first_r = None
for w, first, z in s.accounts():
    if w == "recent":
        z_rec = z; first_r = first; break
    del z
assert z_rec is not None
n = len(z_rec) - 1
mark = s.prices("recent", n); b = s.tape("recent", z_rec)

t1, t4, ix1, wpanels = soi4.build_window_panels("recent", first_r, z_rec, b, bt, z24h)

picks = [
    ("orth_rm4c_end_100", "Room 4h Cont + Endpoint 1:1 (Calmar 3.61, 6.69% cap, -28.9% DD)"),
    ("tri_rm4c_ag4c_end", "0.75× (RoomC + AgreeC + Endpoint) (Calmar 3.66, 7.38% cap, -31.5% DD)"),
    ("tri_rm4c_ag4_end_hi", "1:1:1 RoomC + Agree + Endpoint (Calmar 3.76, 9.12% cap, -40.7% DD)"),
    ("orth_rm4c_end_50", "RoomC + 0.5 Endpoint (Calmar 3.14, 5.07% cap, -26.2% DD, 2.64×)"),
    ("orth_rm4c_mkt_100", "RoomC + Market 1:1 (Calmar 3.28, 15 lose mo, -30.6% DD)"),
    ("blend_ag4c_rm4c_75", "AgreeC + 0.75 RoomC (Calmar 3.02, 5.79% cap, 93.5 bp BE)"),
    ("rm4h_cont_nc_2x", "RoomC 2× (no ML · Calmar 2.82, 5.94% cap, +131.9% CAGR)"),
    ("rm4h_cont_nc", "Room 4h Cont + NoChase (Iter 3 baseline · Calmar 2.51)"),
]

strats = {}
for key, label in picks:
    ts, h = wpanels[key]
    eq, stats, tr = soi.execute_any(z_rec, ts, h, mark, b, 25, "base", log=True)
    eq_h = eq[t1]
    held_eth = tr[np.maximum(0, t1 - 1), 1] * s.bounds[1, 0]
    eth_px = z_rec[t1, 1, 3]
    eth_wt = (held_eth * eth_px) / np.maximum(1.0, eq_h)
    gross_h = (np.abs(tr[np.maximum(0, t1 - 1), :6]) * s.bounds[:, 0] * z_rec[t1, :, 3]).sum(axis=1) / np.maximum(1.0, eq_h)
    strats[key] = {
        "label": label,
        "eq": [int(round(v * 10)) for v in eq_h],
        "ew": [int(round(v * 1000)) for v in eth_wt],
        "gr": [int(round(v * 100)) for v in gross_h],
        "net_pct": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
        "dd": round(float(stats["stressDD"]), 2),
        "fills": int(stats["fills"]),
    }
    print(f"packed {key}: net={strats[key]['net_pct']:+.2f}% dd={strats[key]['dd']:.2f}%", flush=True)

eth_c = CL[ix1, 1]
eth_h = np.array([float(z_rec[max(0, m - 59) : m + 1, 1, 1].max()) for m in t1])
eth_l = np.array([float(z_rec[max(0, m - 59) : m + 1, 1, 2].min()) for m in t1])
eth_o = np.r_[eth_c[0], eth_c[:-1]]
_, eth_ora_lg, zz_legs = soi.zigzag_dir_arr(eth_c, 0.02)

bundle = {
    "base_min": int(first_r),
    "t": [int(v) for v in t1],
    "eth": {
        "o": [int(round(v * 100)) for v in eth_o],
        "h": [int(round(v * 100)) for v in eth_h],
        "l": [int(round(v * 100)) for v in eth_l],
        "c": [int(round(v * 100)) for v in eth_c],
        "ora_lg": round(float(eth_ora_lg), 3),
        "zz": [[int(d), int(a), int(b_i), int(round(p0 * 100)), int(round(p1 * 100))] for d, a, b_i, p0, p1 in zz_legs],
    },
    "strats": strats,
}
b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")
gap_json = pd.read_csv(BASE / "gap_decomp.csv").to_json(orient="records")
sum_df = pd.read_csv(BASE / "summary.csv.gz")
piv_j = sum_df[sum_df.case == "joint"].set_index("rule")["cagr"]
sb = sum_df[sum_df.case == "base"].sort_values("calmar", ascending=False).copy()
sb["joint"] = sb.rule.map(piv_j)
sum_json = sb[["rule", "cap_all_pct", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "be_bp", "grossMax", "joint"]].round(2).to_json(orient="records")
print("Compressed b64 bytes:", len(b64), flush=True)

src_py = (ITER1 / "build_replay.py").read_text(encoding="utf-8")
m = re.search(r'HTML = r"""(.*?)"""', src_py, re.S)
assert m is not None
html = m.group(1)

replacements = [
    ("Iteration 1", "Iteration 4"),
    ("Hit 5.45% recent capture · Calmar 2.23 (+65.3% CAGR)", "Calmar 3.61–3.76 · Up to 9.12% recent capture · 10 rules > Calmar 3.0"),
    (
        "<code>agree_risk_2x</code> &amp; <code>room_1h_2x</code> use <code>~2.5×–2.7×</code> gross exposure (inside <code>5×</code> cap), so drawdowns scale proportionally.",
        "Zero weight fitting — equal/round blends of near-orthogonal engines (<code>corr = 0.093</code> between <code>rm4h_cont_nc</code> &amp; <code>endpoint_risk</code>). Balanced <code>46.4%–47.2%</code> long. <b>Note:</b> top rules run <code>3.2×–4.2×</code> peak gross (inside <code>5×</code> cap); check Iteration 5 for de-levered &amp; robustness tests.",
    ),
    ("Compare baseline (<code>atsl_nc24_10_rsize</code>)", "Compare baseline (<code>rm4h_cont_nc</code>)"),
    ("Part B · All 20 rules (sorted by 3-window Oracle Capture %, total oracle log = 76.936)", "Part B · All 24 rules (sorted by Calmar, total oracle log = 76.936)"),
    ("60 audited <code>base</code> accounts · max err 8.11e-10 USDT", "72 audited <code>base</code> accounts · max err 1.12e-09 USDT · 24/24 all-3-pos"),
    ("strat: 'agree_risk_2x'", "strat: 'orth_rm4c_end_100'"),
    ("cmp = DB.strats['atsl_nc24_10_rsize']", "cmp = DB.strats['rm4h_cont_nc']"),
    ("S.strat !== 'atsl_nc24_10_rsize'", "S.strat !== 'rm4h_cont_nc'"),
    ("vs atsl_nc24_10_rsize (dashed)", "vs rm4h_cont_nc (dashed)"),
]
for old, new in replacements:
    assert old in html, f"missing template string: {old!r}"
    html = html.replace(old, new)

out = html.replace("__B64__", b64, 1).replace("__GAP__", gap_json, 1).replace("__SUM__", sum_json, 1)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes", flush=True)
