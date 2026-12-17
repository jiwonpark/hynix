"""Independent consistency verification for swing-relative-hours saved artifacts."""
import numpy as np
import pandas as pd

import safety as s
import feasible_joint as capacity
from srh_signals import BASE, COINS, FIXED, FAST, stored, compute_weights
from srh_replay import directions


def read_gz(name):
    return pd.read_csv(BASE / f"{name}.csv.gz", float_precision="round_trip")


def same(a, b, rtol=1e-9, atol=1e-7):
    np.testing.assert_allclose(a, b, rtol=rtol, atol=atol)


def verify():
    # 1. Cross sequences & panel reconstruction
    crosses = read_gz("raw_crosses")
    counts = pd.read_csv(BASE / "raw_counts.csv", float_precision="round_trip").set_index(
        ["window", "coin", "fast"]
    )
    assert len(counts) == 3 * 6 * 7 == 126
    assert len(crosses) == int(counts.golden.sum() + counts.death.sum())

    panels = {}
    for w in FIXED:
        with np.load(BASE / f"{w}_panel.npz") as z:
            panels[w] = (z["decision"], z["raw"], z["relratio"], z["relrank"])

    for (w, c, n), grp in crosses.groupby(["window", "coin", "fast"], sort=False):
        idx = grp.decision.values
        sign = grp.side.values
        row = counts.loc[(w, c, n)]
        t, rv, _, _ = panels[w]
        first, days = s.windows[w]
        assert int((sign > 0).sum()) == int(row.golden)
        assert int((sign < 0).sum()) == int(row.death)
        assert (np.diff(idx) > 0).all() and (np.diff(sign) != 0).all() and (np.abs(sign) == 1).all()
        assert idx[0] >= 0 and idx[-1] < days * 1440 and ((idx + first) % 60 == 0).all()
        at = idx.searchsorted(t, "right")
        np.testing.assert_array_equal(np.r_[-sign[0], sign][at], rv[:, COINS.index(c), FAST.index(n)])
    print(f"raw crosses verified: {len(crosses)} events", flush=True)

    # 2. Entry signals & weights match panels
    entries = read_gz("entry_signals")
    obs = read_gz("accounts")
    periods = read_gz("periods")
    summary = read_gz("summary")
    params = pd.read_csv(BASE / "parameters.csv")

    assert len(params) == 46
    rules = list(params.rule)
    assert len(obs) == 46 * 5 * 3 == 690
    assert len(periods) == 46 * 5 * 89 == 20470
    assert len(summary) == 46 * 5 == 230
    assert set(obs.rule) == set(rules) and set(obs.case) == set(s.costs)
    assert not obs.duplicated(["window", "rule", "case"]).any()
    assert not summary.duplicated(["rule", "case"]).any()
    assert (periods.step == 60).all() and (periods.hours == 1).all()

    total_decisions = 0
    for w in FIXED:
        first, days = s.windows[w]
        t, rv, qv, uv = panels[w]
        base_sig, weights = compute_weights(rv, qv, uv)
        total_decisions += len(t)
        sig = entries[entries.window == w]
        np.testing.assert_array_equal(sig.decision.values, t)
        for bname, bw in base_sig.items():
            np.testing.assert_array_equal(
                sig[[f"{bname}_{c}" for c in COINS]].values, np.sign(bw).astype("i1")
            )
            if bname.startswith("rel"):
                assert np.abs(bw.sum(axis=1)).max() <= 1e-12
        for k, h in weights.items():
            assert (obs[(obs.window == w) & (obs.rule == k)].signals == np.count_nonzero(h)).all()
            assert abs(h).max() <= 2.00000001 and np.sum(abs(h), axis=1).max() <= 4.00000001

        date = pd.Timestamp(first * 60, unit="s", tz="UTC").tz_convert("Asia/Seoul")
        until = date + pd.Timedelta(days=days)
        for unit, dates in [
            ("month", pd.date_range(date.ceil("D"), until.floor("D"), freq="MS")),
            ("block", pd.date_range(date, until, freq="30D")),
        ]:
            sample = periods[(periods.window == w) & (periods.unit == unit)]
            assert len(sample) == 46 * 5 * (len(dates) - 1)
            for _, c in sample.groupby(["case", "rule"]):
                assert list(c.start) == list(dates[:-1].strftime("%Y-%m-%d %H:%M"))
                assert list(c.end) == list(dates[1:].strftime("%Y-%m-%d %H:%M"))
                same(c["last"].values[:-1], c["first"].values[1:])
                if unit == "block":
                    assert c["first"].iloc[0] == 1000.0
    assert len(entries) == total_decisions
    assert np.array_equal(periods.net.isna(), periods["first"].eq(0))
    valid_p = periods["first"] > 0
    same(100.0 * (periods.loc[valid_p, "last"] / periods.loc[valid_p, "first"] - 1.0), periods.loc[valid_p, "net"])

    # 3. Summary table matches accounts and periods
    for row in summary.itertuples():
        sub = obs[(obs.rule == row.rule) & (obs.case == row.case)]
        assert len(sub) == 3
        ok = bool((sub.invalid == 0).all() and (sub.peakBound <= 5.00000001).all() and (sub.dead < 0).all())
        assert int((sub.invalid > 0).sum()) == int(row.rejected)
        assert int((sub.dead >= 0).sum()) == int(row.depleted)
        for w in FIXED:
            same(getattr(row, w), sub[sub.window == w].net_pct.iloc[0])
        same(row.worst_dd, sub.stressDD.min())
        for key, cnt in [("month", 43), ("block", 46)]:
            seg = periods[(periods.rule == row.rule) & (periods.case == row.case) & (periods.unit == key)]
            assert len(seg) == cnt
            win = int(((seg["first"] > 0) & (seg["last"] >= 2.0 * seg["first"])).sum())
            loss = int(((seg["first"] > 0) & (seg["last"] < seg["first"])).sum())
            assert win == int(getattr(row, f"{key}_pass"))
            assert loss == int(getattr(row, f"{key}_loss"))
            ok &= win == cnt
        assert ok == bool(summary.loc[row.Index, "pass"])

    # 4. Audit & leg reconciliation
    audit = read_gz("audit")
    legs = read_gz("legs")
    hist = obs[(obs.dead < 0) & obs.case.isin(["base", "joint"])].copy()
    hist["id"] = hist.rule + "/" + hist.case
    assert len(audit) == len(hist) and len(legs) == len(audit) * 6
    assert (audit.largest_fraction <= 0.25000001).all() and audit.error.max() < 1e-6
    both = hist.set_index(["window", "id"]).sort_index()
    same(1000.0 + legs.groupby(["window", "id"]).net.sum(), both.ending)
    table = audit.set_index(["window", "id"]).sort_index()
    for k, z in [("peak", "peakBound"), ("opened", "increases"), ("stressDD", "stressDD"), ("fills", "fills"), ("invalid", "invalid")]:
        same(table[k], both[z])
    print(
        f"verified {len(obs)} accounts, {len(periods)} periods, {len(summary)} comparisons, "
        f"{int(summary['pass'].sum())} passed, {len(audit)} audits ({int(audit.minutes.sum())} mins, "
        f"{int(audit.fills.sum())} fills, max_err={audit.error.max():.2e})",
        flush=True,
    )

    # 5. Episode & coin attribution checks
    ep_sum = pd.read_csv(BASE / "episode_summary.csv")
    coin_attr = pd.read_csv(BASE / "coin_attribution.csv")
    day_sum = pd.read_csv(BASE / "daily_summary.csv")
    base_surv = obs[(obs.case == "base") & (obs.dead < 0)].set_index(["window", "rule"])
    assert len(ep_sum) == len(base_surv) and len(day_sum) == len(base_surv)
    cnet = coin_attr.groupby(["window", "rule"]).net.sum()
    for (w, r), brow in base_surv.iterrows():
        ds = day_sum[(day_sum.window == w) & (day_sum.rule == r)].iloc[0]
        same(ds.net_total_usd, brow.ending - 1000.0, atol=1e-5)
        if (w, r) in cnet.index:
            same(cnet.loc[(w, r)], brow.ending - 1000.0, atol=1e-5)
    print(f"verified {len(ep_sum)} base episode/daily/coin decompositions", flush=True)

    # 6. Bounds check
    dual = capacity.dual
    q = read_gz("permissions")
    u = read_gz("bounds")
    for k, h in directions().items():
        v = q[q.rule == k].set_index("coin").loc[s.A]
        row = u[u.rule == k].iloc[0]
        same(v.long, (h == 1).sum(0))
        same(v.short, (h == 2).sum(0))
        same(v.both, (h == 3).sum(0))
        value = sum(min(int(a), int(b)) for a, b in zip(v.free, v.unclipped))
        assert value == int(row.value) and int(row.required) == dual.need
        assert bool(row.excluded) == (value < dual.need)
        same(dual.n.ceiling(100000 * value, dual.need) / 100, row.limit)
    print(f"verified {len(u)} block-22 capacity bounds", flush=True)


if __name__ == "__main__":
    verify()
