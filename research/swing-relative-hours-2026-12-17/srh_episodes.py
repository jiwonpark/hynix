"""Episode, daily PnL, tail-loss, leverage-time, and concentration diagnostics.

Runs on all surviving base-cost accounts from swing-relative-hours.
"""
import gc
import sys
import numpy as np
import pandas as pd

import safety as s
from srh_replay import execute60
from srh_signals import BASE, stored, record_csv


def decompose(first, z, trace, book, equity):
    step = s.bounds[:, 0]
    episodes = []
    daily_mat = np.zeros((len(trace), 6))
    n = len(trace)
    for j, c in enumerate(s.A):
        pos = trace[:, j] * step[j]
        old = np.r_[0.0, pos[:-1]]
        assert (old * pos >= 0).all()
        delta = pos - old
        fill = np.where(delta > 0, book[:, j, 3], book[:, j, 1])
        fee = np.abs(delta) * fill * 0.0005
        funding = -old * z[1:, j, 4]
        pnl = old * (z[1:, j, 3] - z[:-1, j, 3]) + delta * (z[1:, j, 3] - fill)
        net = pnl + funding - fee
        daily_mat[:, j] = net

        active = pos != 0
        edges = np.flatnonzero(np.diff(np.r_[False, active, False].astype("i1"))).reshape(-1, 2)
        if not len(edges):
            continue

        # Prefix sums for O(1) per-episode accounting
        c_net = np.r_[0.0, net.cumsum()]
        c_pnl = np.r_[0.0, pnl.cumsum()]
        c_fnd = np.r_[0.0, funding.cumsum()]
        c_fee = np.r_[0.0, fee.cumsum()]
        c_cash = np.r_[0.0, (-delta * fill + funding - fee).cumsum()]
        c_add = np.r_[0.0, (np.abs(delta) * fill * (delta * pos > 0)).cumsum()]
        c_ord = np.r_[0, (delta != 0).astype("i8").cumsum()]

        starts = edges[:, 0]
        ends = edges[:, 1]
        closed = ends < n
        ks = np.minimum(ends + 1, n)

        ep_net = c_net[ks] - c_net[starts]
        ep_chk = (c_cash[ks] - c_cash[starts]) + pos[ks - 1] * z[ks, j, 3]
        assert np.all(np.abs(ep_chk - ep_net) <= 1e-6 + 1e-9 * np.abs(ep_net))
        ep_add = c_add[ks] - c_add[starts]
        assert (ep_add > 0).all()

        ep_fee = c_fee[ks] - c_fee[starts]
        ep_fnd = c_fnd[ks] - c_fnd[starts]
        ep_pnl = c_pnl[ks] - c_pnl[starts]
        ep_ord = c_ord[ks] - c_ord[starts]
        sides = np.sign(pos[starts]).astype("i1")
        end_min = ks - 1 + (~closed).astype("i8")
        mins = ends - starts

        df_c = pd.DataFrame(
            {
                "coin": c,
                "side": sides,
                "entry_min": first + starts,
                "end_min": first + end_min,
                "closed": closed,
                "added": ep_add,
                "turnover": ep_fee * 2000.0,
                "fees": ep_fee,
                "funding": ep_fnd,
                "price": ep_pnl,
                "net": ep_net,
                "minutes": mins,
                "orders": ep_ord,
            }
        )
        episodes.append(df_c)

    np.testing.assert_allclose(equity, 1000.0 + np.r_[0.0, daily_mat.sum(1).cumsum()], rtol=1e-7, atol=1e-6)
    if episodes:
        return pd.concat(episodes, ignore_index=True), daily_mat
    return pd.DataFrame(
        columns="coin side entry_min end_min closed added turnover fees funding price net minutes orders".split()
    ), daily_mat


def main():
    accounts = pd.read_csv(BASE / "accounts.csv.gz", float_precision="round_trip")
    base_acc = accounts[accounts.case == "base"].set_index(["window", "rule"])

    ep_summaries = []
    side_rows = []
    day_stats = []
    coin_rows = []
    keep_detail = {
        "raw_64_128_g1", "raw_128_256_g1", "relrank_128_256_g1",
        "raw_64_128_g4", "raw_128_256_g4", "relratio_64_128_g4", "relrank_128_256_g4",
    }
    detail_ep = []
    detail_day = []

    for w, first, z in s.accounts():
        days_total = s.windows[w][1]
        t, v = stored(w)
        b = s.tape(w, z)
        mark = s.prices(w, len(z) - 1)
        cuts = np.r_[0, np.arange((-first - 540) % 1440, len(z) - 1, 1440), len(z) - 1]
        assert (np.diff(cuts) > 0).all()
        day_labels = s.kst(first + cuts[:-1]).strftime("%Y-%m-%d").to_numpy()
        day_mins = np.diff(cuts)

        for key, h in v.items():
            arow = base_acc.loc[(w, key)]
            if arow["dead"] >= 0:
                continue
            eq, stats, tr = execute60(z, t, h, mark, b, 25, "base", True)
            assert stats["dead"] < 0
            held = tr[:, :6]
            gross = (np.abs(held) * s.bounds[:, 0] * z[1:, :, 3]).sum(axis=1)
            above_5x = int((gross > 5.0 * eq[1:]).sum())

            ep, pnl_mat = decompose(first, z, tr, b, eq)
            np.testing.assert_allclose(ep.net.sum() if len(ep) else 0.0, eq[-1] - 1000.0, atol=1e-6)
            assert (int(ep.orders.sum()) if len(ep) else 0) == int(stats["fills"])

            closed = ep[ep.closed] if len(ep) else ep
            n_closed = len(closed)
            n_win = int((closed.net > 0).sum()) if n_closed else 0
            ep_summaries.append(
                dict(
                    window=w, rule=key, total_episodes=len(ep), closed_episodes=n_closed,
                    closed_per_day=n_closed / days_total,
                    winners=n_win, win_rate_pct=(100.0 * n_win / n_closed) if n_closed else np.nan,
                    net_per_closed=(float(closed.net.mean()) if n_closed else np.nan),
                    median_closed=(float(closed.net.median()) if n_closed else np.nan),
                    worst_closed=(float(closed.net.min()) if n_closed else np.nan),
                    best_closed=(float(closed.net.max()) if n_closed else np.nan),
                    mins_above_5x=above_5x,
                    max_run_above_5x=int(stats["maxAbove"]),
                    gross_max=float(stats["grossMax"]),
                    brakes=int(stats["brakes"]),
                    forced=int(stats["forced"]),
                )
            )
            if n_closed:
                for side, grp in closed.groupby("side"):
                    a = grp.net
                    side_rows.append(
                        dict(
                            window=w, rule=key, direction=int(side), n=len(a),
                            winners=int((a > 0).sum()), hit_pct=float(100.0 * (a > 0).mean()),
                            gains=float(a[a > 0].sum()), losses=float(a[a < 0].sum()),
                            total=float(a.sum()), worst=float(a.min()), best=float(a.max()),
                        )
                    )
                for coin, grp in ep.groupby("coin"):
                    coin_rows.append(
                        dict(
                            window=w, rule=key, coin=coin, episodes=len(grp),
                            closed=int(grp.closed.sum()),
                            price=float(grp.price.sum()), funding=float(grp.funding.sum()),
                            fees=float(grp.fees.sum()), net=float(grp.net.sum()),
                        )
                    )

            by_day = np.add.reduceat(pnl_mat, cuts[:-1], axis=0)
            np.testing.assert_allclose(by_day.sum(1), np.diff(eq[cuts]), atol=1e-7)
            day_net = by_day.sum(1)
            day_pct = (eq[cuts[1:]] / eq[cuts[:-1]] - 1.0) * 100.0
            i_worst = int(np.argmin(day_pct))
            i_best = int(np.argmax(day_pct))
            i_worst_usd = int(np.argmin(day_net))
            i_best_usd = int(np.argmax(day_net))
            abs_sum = float(np.abs(day_net).sum())
            pos_sum = float(day_net[day_net > 0].sum())
            neg_sum = float(day_net[day_net < 0].sum())
            top5_pos = float(np.sort(day_net)[-5:].sum()) if len(day_net) >= 5 else pos_sum
            top5_neg = float(np.sort(day_net)[:5].sum()) if len(day_net) >= 5 else neg_sum
            day_stats.append(
                dict(
                    window=w, rule=key, days=len(day_net),
                    worst_day_pct=float(day_pct[i_worst]), worst_day=str(day_labels[i_worst]),
                    best_day_pct=float(day_pct[i_best]), best_day=str(day_labels[i_best]),
                    p01_day_pct=float(np.percentile(day_pct, 1)),
                    p05_day_pct=float(np.percentile(day_pct, 5)),
                    worst_day_usd=float(day_net[i_worst_usd]),
                    best_day_usd=float(day_net[i_best_usd]),
                    top1_pos_share=(float(day_net[i_best_usd]) / pos_sum) if pos_sum > 0 else np.nan,
                    top5_pos_share=(top5_pos / pos_sum) if pos_sum > 0 else np.nan,
                    top1_neg_share=(float(day_net[i_worst_usd]) / neg_sum) if neg_sum < 0 else np.nan,
                    top5_neg_share=(top5_neg / neg_sum) if neg_sum < 0 else np.nan,
                    abs_pnl_sum=abs_sum,
                    net_total_usd=float(day_net.sum()),
                )
            )

            if key in keep_detail:
                ep = ep.copy()
                ep["entry"] = s.kst(ep["entry_min"].to_numpy()).astype(str)
                ep["end"] = s.kst(ep["end_min"].to_numpy()).astype(str)
                ep["window"] = w
                ep["rule"] = key
                detail_ep.append(ep.drop(columns=["entry_min", "end_min"]))
                dq = pd.DataFrame(by_day, columns=s.A)
                dq["window"] = w
                dq["rule"] = key
                dq["day"] = day_labels
                dq["minutes"] = day_mins
                dq["opening"] = eq[cuts[:-1]]
                dq["ending"] = eq[cuts[1:]]
                dq["net_pct"] = day_pct
                detail_day.append(dq)

            del tr, pnl_mat
        del b, z, mark
        gc.collect()
        print(f"episodes decomposed for {w}", flush=True)

    record_csv("episode_summary", pd.DataFrame(ep_summaries), gz=False)
    record_csv("closed_sides", pd.DataFrame(side_rows), gz=False)
    record_csv("daily_summary", pd.DataFrame(day_stats), gz=False)
    record_csv("coin_attribution", pd.DataFrame(coin_rows), gz=False)
    if detail_ep:
        record_csv("sample_episodes", pd.concat(detail_ep, ignore_index=True), gz=True)
        record_csv("sample_daily", pd.concat(detail_day, ignore_index=True), gz=True)
    print(f"saved {len(ep_summaries)} episode summaries, {len(day_stats)} daily summaries", flush=True)


if __name__ == "__main__":
    main()
