"""Build self-contained Oracle-vs-Strategy interactive replay.html for Iteration 3."""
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
import soi3_run as soi3

soi = soi3.soi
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

t1, t4, ix1, wpanels = soi3.build_window_panels("recent", first_r, z_rec, b, bt, CL, vol_24, z24h, ema4, ema12)

picks = [
    ("rm4h_cont_nc", "Room 4h Cont + NoChase (no ML · Calmar 2.51, -24.4% DD)"),
    ("blend_ag4_rm4c_add", "Agree + 0.5 Room 4h Cont (Calmar 2.43, +65.3% CAGR, -26.9% DD)"),
    ("blend_ag4_rm4en_15x", "1.5× Agree + 0.75 Room EN (5.89% cap, Calmar 2.41, +89.3% CAGR)"),
    ("ag4h_cont", "Agree 4h Cont (low DD · Calmar 2.36, -16.1% DD)"),
    ("rm4h_cont_cap10", "Room 4h Cont Cap 1.0 (1.28× gross · Calmar 1.97, -20.4% DD)"),
    ("rm4h_ema_nc_2x", "Room 4h EN 2× (no ML · +96.4% CAGR, Calmar 2.22)"),
    ("endpoint_risk", "Endpoint Risk 4h (corr 0.09 vs Room · +61.3% recent)"),
    ("agree_risk_2x", "Agree Risk 2× (Iter 1 baseline · 5.45% cap, Calmar 2.23)"),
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
    ("Iteration 1", "Iteration 3"),
    ("Hit 5.45% recent capture · Calmar 2.23 (+65.3% CAGR)", "NEW #1 Calmar 2.51 (no ML) · 5.89% recent capture · 24/24 all-3-pos"),
    (
        "<code>agree_risk_2x</code> &amp; <code>room_1h_2x</code> use <code>~2.5×–2.7×</code> gross exposure (inside <code>5×</code> cap), so drawdowns scale proportionally.",
        "<code>rm4h_cont_nc</code> hits <b>Calmar 2.51</b> with <b>no ML</b> (<code>173.9 bp</code> BE fee, <code>2.03×</code> gross). <code>blend_ag4_rm4en_15x</code> reaches <b>5.89%</b> recent capture (<code>2.83×</code> gross, <code>-37.0%</code> DD).",
    ),
    ("Compare baseline (<code>atsl_nc24_10_rsize</code>)", "Compare baseline (<code>agree_risk_2x</code>)"),
    ("Part B · All 20 rules (sorted by 3-window Oracle Capture %, total oracle log = 76.936)", "Part B · All 24 rules (sorted by Calmar, total oracle log = 76.936)"),
    ("60 audited <code>base</code> accounts · max err 8.11e-10 USDT", "72 audited <code>base</code> accounts · max err 7.40e-10 USDT · 24/24 all-3-pos"),
    ("strat: 'agree_risk_2x'", "strat: 'rm4h_cont_nc'"),
    ("cmp = DB.strats['atsl_nc24_10_rsize']", "cmp = DB.strats['agree_risk_2x']"),
    ("S.strat !== 'atsl_nc24_10_rsize'", "S.strat !== 'agree_risk_2x'"),
    ("vs atsl_nc24_10_rsize (dashed)", "vs agree_risk_2x (dashed)"),
]
for old, new in replacements:
    assert old in html, f"missing template string: {old!r}"
    html = html.replace(old, new)

out = html.replace("__B64__", b64, 1).replace("__GAP__", gap_json, 1).replace("__SUM__", sum_json, 1)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes", flush=True)
