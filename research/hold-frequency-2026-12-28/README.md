# Hold research · More trades with a higher win rate

**Fixed reversal and pullback rules on a supervised strategy.** Boosted trees and a neural network help size the original breakouts. Ridge regression estimates the value of retaining existing units. No reinforcement learning. This is local simulation research dated 28 December 2026. Live trading is unchanged.

[Interactive replay](http://127.0.0.1:60192/archive?s=257&e=0&w=2&c=1&risk=dd&year=2026#chart) · [33 qualifiers and their rules](index.md) · [Monthly results](all-months.csv) · [Full screen](screen.csv) · [Detailed comparisons](tested.csv) · [December paper trades](december-trades.csv)

## Published yearly replays

The [hourly replay](https://control.jiwonova.com/skhynix/binance-hourly-replay.html?strategy=hold#monthly)
uses Hold's monthly overlay for all three strategy choices. Existing Hold and
Confirmed turns links still work. Run `python3 -B export_hold_months.py` here
after exporting the yearly files with the local archive running. The browser
loads static historical data and checks the live strategy separately using
the read-only desk status endpoint. Run `node tests/test_hold_monthly.mjs`
at the repository root to reconcile daily marks, compounded bands, drawdown
and 43 complete months per strategy.

The chart colors month segments by changes in portfolio equity, including
unrealized P&L. Asterisks indicate partial months. The comparison panel includes
only complete KST months, with the original five-coin HistGB research proxy as
an optional benchmark. The HistGB view uses base-case row 0 and compares
against Hold. XRP is excluded. The archive uses a historical approximation
of HistGB and cannot reproduce the current model or its exact settings.
January 2024 includes the first nine hours in the 2023
chart. The independent December 2025 histories are never joined. Adverse
drawdowns use the original simulation's running peak. The position list shows
trades overlapping the focused month, with their full replay-period results.

[Hold · All idle hours](https://control.jiwonova.com/skhynix/hold-replay.html) and [Confirmed turns · shared](https://control.jiwonova.com/skhynix/confirmed-turns-replay.html) use base-case rows 182 and 257. The four replay periods match the [annual study](../burst-yearly-replay/README.md). They are selected historical tests with simulated costs. They do not represent live results or four complete calendar years.

| Hold period | Days | Start USDT | End USDT | Net | Worst adverse drawdown | Opened | Closed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2023 | 365 | 1,000.00 | 6,115.50 | +511.55% | −27.01% | 336 | 335 |
| 2024 | 335 | 6,115.50 | 20,656.96 | +237.78% | −31.39% | 348 | 349 |
| 2025 | 335 | 1,000.00 | 4,488.09 | +348.81% | −26.42% | 328 | 326 |
| 2026 | 360 | 1,000.00 | 5,634.46 | +463.45% | −30.79% | 350 | 348 |

The first two rows share a 700-day account. One BTC position spans the boundary at 2024-01-01 09:00 KST. Its P&L through the boundary equals the account gain less all closed positions. The exporter derives its funding from that amount, actual simulated fill cash flows and commissions. The next period starts with that marked inventory. Neither side adds a fill or entry signal. The running drawdown peak and moving-average history continue across this boundary. The other two rows each start a new account.

With the original local study running on port 60192, run `python3 -B research/hold-frequency-2026-12-28/export_turns.py` from the repository root. The exporter shares candles for 2023–2025 between strategies and preserves the existing 360-day files. Run `node tests/test_strategy_home.js` to reconcile the portfolio marks, fees, funding, trade counts and signals. The static web pages work without the local research server.

## Terminal rollout · December 29

**Confirmed turns · shared** is replay row 257 and terminal strategy `hold_frequency_retrace_one`. Select it in Burst HistGB to preview it. The authenticated replacement flow checks that the six markets are flat and free of working orders. It preserves the previous configuration and starts with signals from completed hours after activation. Publishing this option leaves the running strategy unchanged.

The terminal uses the six-coin paper model with 5× exchange leverage and a 4.5× gross limit for additions. A breakout requests 99% of its original target. A turn requests 10% of equity divided by the number of fresh turn signals that hour, with a minimum divisor of one. Hourly sizing uses remaining capacity. Turn exits default to a 0.6% favorable move, a 3% adverse move or 24 hours. Price tests use completed five-minute closes relative to the signal price. Orders follow five minutes later. These are bot-managed exits and can slip. Breakouts have their own separate exit rules.

After rebuilding the research inputs below, use `python3 -B "$HYNIX/research/hold-frequency-2026-12-28/verify_turns.py"` with the same environment to compare the terminal with the archived turn signals and [paper histories](paper-history.csv), including the [later sample](paper-later.csv). The archive table uses a different fill model. See `tests/test_burst_hold.py` for offline tests with a simulated exchange.

## Original research decision

Keep the live Hold configuration. Follow **Confirmed turns · shared** and **Quiet reversal · 5% size** on new observations. The first was most consistent under cost changes. The second traded more often, won more often and lost less in the short December test. The incremental advantage of each remains uncertain. Every available period has been inspected.

All 33 qualifiers improved profit, adverse drawdown, trade count and win rate over six-coin Hold in each of three base histories. Two variants kept all four advantages in all 15 execution comparisons. Both failed the later December paper comparison. The three candidates that kept all four advantages in the 4.5× paper simulator for the three histories and December were Quiet reversal · 5% size, Quiet + pullback · one signal and Quiet + pullback · mixed market. They passed 11, 13 and 12 of the 15 historical execution comparisons respectively. None passed everything.

| Six-coin portfolio | Openings | Openings per day | Closed wins | Net 700d | Net 335d | Net 360d | Worst DD | Losing months |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Hold · All idle hours | 1,362 | 0.976 | 704/1,358 · 51.84% | +1,965.70% | +348.81% | +463.45% | −31.39% | 8/43 |
| Confirmed turns · shared | 1,795 | 1.287 | 997/1,791 · 55.67% | +2,021.84% | +394.78% | +482.46% | −30.53% | 9/43 |
| Confirmed turns · capped | 1,782 | 1.277 | 990/1,778 · 55.68% | +2,012.74% | +390.74% | +472.29% | −30.71% | 9/43 |
| Quiet reversal · 5% size | 2,010 | 1.441 | 1,144/2,006 · 57.03% | +2,018.93% | +377.13% | +468.47% | −30.69% | 10/43 |
| Quiet + pullback · 12h | 2,487 | 1.783 | 1,436/2,483 · 57.83% | +2,012.73% | +381.48% | +468.55% | −30.63% | 10/43 |
| Two reversals · 48h | 2,390 | 1.713 | 1,441/2,386 · 60.39% | +1,976.89% | +383.06% | +470.22% | −30.67% | 10/43 |

The three histories start with 1,000 USDT each and have gaps. The net returns are cumulative, after trading fees and funding. Each opening is a new position from flat. Fills and changes to an existing position do not count. Profitable closed trades have positive P&L after costs. Remaining positions use the final mark and stay out of win rate. Confirmed turns had entries on 711 of 1,395 days against Hold’s 645. The extra trades cluster. A higher count did not eliminate idle days.

| Period in KST | Hold → Confirmed turns openings | Closed win rate | Worst adverse DD |
|---|---:|---:|---:|
| Jan 1, 2023 – Dec 1, 2024 | 684 → 908 | 52.05% → 55.18% | −31.39% → −30.53% |
| Jan 13 – Dec 14, 2025 | 328 → 435 | 53.07% → 58.66% | −26.42% → −26.12% |
| Dec 14, 2025 – Dec 9, 2026 | 350 → 452 | 50.29% → 53.78% | −30.79% → −30.50% |

## What the tests reveal

- Against the previous price-vote research control with no extra entries, Confirmed turns changed returns by −4.65, +10.38 and +14.38 percentage points. Replaying the supplemental targets alone in separate accounts gave −0.62%, +0.77%, +1.65%. None of the 33 isolated additions made money in all three histories. A high win rate can come from many small winners and a few larger losses. [Isolated results](isolated.csv)
- In [18 removal tests](leave-one-out.csv), disabling only the additional exposure of one coin at a time kept all four advantages for Confirmed turns in every history. Original signals, model weights and cross-coin effects remain fixed. The no-extra-entry scheduler reproduced the price-vote control in all histories.
- With older rebuilt inputs, Confirmed turns lost 76.52 points of return relative to Hold and drew down 0.61 points more in the oldest period. It won all four comparisons in the other two. Under ordinary inputs with doubled fees, Quiet reversal trailed Hold by 6.15 points in the recent period. The 15 tests are three histories times five settings. They use 5 or 10 basis points per fill with 5 or 10 minutes of delay, plus a fifth case with 5 basis points per fill, 5 minutes of delay and 5 basis points adverse execution. Rebuilding is separate.
- Confirmed turns beat Hold in 22 of 43 complete KST months. Resampling seven-day blocks 5,000 times within each history with both paths paired gives a daily log-growth advantage of +1.13 basis points, with a descriptive 95% interval from −0.72 to +3.24. The interval includes zero even before adjusting for strategy selection. See [results](results.csv).
- In the [terminal paper engine](paper-history.csv) using 4.5× as the gross limit on additions, Confirmed turns returned +2,311.68%, +410.97%, +536.01% against +2,302.98%, +365.34%, +515.94% for Hold. Maximum close-based drawdown improved by 0.22, 1.84 and 0.39 points. The simulator uses a final 2.5× per-coin cap and five-minute closes. It omits live order book, lot size, margin and reconciliation checks. Use matched comparisons within each engine.
- [Dec 10 at 09:00 through Dec 28 at 09:00 KST](paper-later.csv) started flat. Hold opened 13 positions, won 5, lost 1.160% and drew down 7.685%. Confirmed turns opened 22, won 11, lost 1.505% and drew down 8.002%. Nine additions relative to the price-vote control had six wins but lost 3.55 USDT. Simultaneous BTC and BNB longs on Dec 23 lost 5.29 USDT combined. Quiet reversal opened 18, won 10, lost 1.009% and drew down 7.572%. Seven of 33 beat Hold on all four here. All lost money. This is short, previously viewed history. The replay chart ends on Dec 9 and excludes this separate test.

## Signal and timing

Use completed Binance USDT perpetual data for BTC, ETH, SOL, XRP, BNB and DOGE, including turnover, taker flow, price ranges and signed funding. Every hour Hold follows a four-hour move beyond two normalized units on four-hour turnover above twice its baseline, subject to 30-day directional risk. The units use twice the weekly hourly volatility and four times the median hourly turnover respectively. Both signs qualify. The standard trade request expires on an 8% favorable five-minute close or after 48 hours. The risk and inventory sizing can shrink or reverse a small target. Repeated calls leave the running clock intact.

The new rules retain 99% of the active primary target. An existing position may remain if supported by the 24h channel, or a majority of the 24h forecast, 72h forecast and direction of greater summed squared five-minute log returns over four hours. Original Hold uses the channel or 24h forecast. Retention cannot create a new position. Weekly ridge forecasts use up to 180 prior days and matured holding outcomes including costs, with a downside penalty. The tree and NN size models estimate the probability of a directional gain above 0.2% at 48 hours using price, volatility, flow and market features. XRP uses the tree alone. Archived sizing fits use label cutoffs Dec 26, 2022, Dec 27, 2023, Dec 1, 2024 and Dec 8, 2025. All dates have since been reused to choose rules.

**Confirmed turns** sums three directional calls. Opposing votes cancel. Long and short are symmetric.

1. Trade against an hourly move over twice hourly volatility when turnover is under 1.5 times its prior weekly hourly mean and the last 15 minutes have turned back.
2. Follow the prior hour’s net breakout direction if at least two other coins supported it on balance, this coin pulled back over the latest hour, and the last 15 minutes turned in favor.
3. Trade against a four-hour move over twice hourly volatility when hourly turnover exceeds twice normal, the last hour has turned and the seven-day return agrees with the trade.

Volatility for the extra signals is the root mean square of 168 hourly log returns ending four hours ago, floored at 0.1%. Skip the first 172 hourly observations. Compute every signal before positions or capacity. A simultaneous original signal takes priority. Existing primary requests and uninterrupted retention take priority at execution. For the shared variant, each active supplemental target is 10% of equity divided by that hour’s additional signal count, floored at a divisor of one. That divisor is recalculated hourly. The capped version uses 5% per coin and 10% across all active extras. Both fit inside spare capacity up to 3× active exposure. End the request on a completed five-minute close 0.6% favorable or 3% adverse from the signal mark, a 24-hour timeout, or primary takeover. These are price thresholds. Realized returns depend on delays, costs and resizing.

The archive uses a shared 5× entry ceiling, exchange lot rounding, volume caps, side-specific five-minute VWAP fills after at least five minutes, 5 basis points per fill and signed funding with a proxy for some early marks. The countertrend adjustment follows the initial per-coin limit. Worst adverse drawdown uses five-minute extremes in the older history and conservative hourly ranges later. It is a stress estimate with no liquidation simulation.

## Research trail

[Intraday return predictability in the cryptocurrency markets](https://www.sciencedirect.com/science/article/abs/pii/S1062940822000833) motivated separating continuation from reversals by turnover and move size. [Novy-Marx on multiple signals](https://www.nber.org/papers/w21329) motivates concern over trying many rules. Neither establishes that these strategies will be profitable.

[Search plan](plan.md) · [Replay checks](panel-checks.csv) · [Terminal check](paper-history.csv) · [All results](results.csv). Phase one tried 32 variants with zero all-window passes. The next 38 yielded 15 and the last 49 yielded 18. These are selected, related specifications. The replay adds rows 257–289 on local port 60192. Its global Tests column still scores the five-coin HistGB proxy. The new comparison above the selected chart uses Hold, row 182, for all four metrics across the six coins. The per-coin panel gives that coin’s own win rate. All 67 sampled panels reconciled to the stored results. Visual inspection included the ETH 30-day view, moving averages, entry signals and P&L triangles.

## Reproduction

Run `python3 -B test_results.py` here to audit the saved tables with only the standard library. The large price history, compiled backtester, prior research code, model inputs, December snapshot and generated replay arrays stay in the local archive. For an existing study, set `STUDIES` to its parent and run `bash open.sh` in `$STUDIES/hold-frequency-20261228`. Shut down an existing instance first or choose a different port with `PORT`.

Rebuild only in a working copy under the studies directory with the Python files and open.sh from this folder. It needs market.zip and context.npz from the original study. Required siblings include hold-thresholds-20261227, hold-clock-20261228, swing-launch-concentration and their linked archives. HYNIX points to the repository. Use the same environment as the yearly replay.

```bash
export STUDIES="$(dirname "$PWD")"
export PYTHONPATH="$HYNIX:$STUDIES/hold-thresholds-20261227:$STUDIES/hold-clock-20261228"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python3 -B freq.py
python3 -B phase2.py
python3 -B phase3.py
python3 -B validate.py
python3 -B paper.py
python3 -B paper.py archive retrace_one dip_half pair_fast fade_slow retrace_two dip_rebound
python3 -B more.py
python3 -B diagnose.py
python3 -B robustness.py
python3 -B catalogue.py
python3 -B analysis.py
python3 -B test_results.py
bash open.sh
```

Run `python3 -B verify.py` separately while the local replay is serving. Only simulated accounts enter this report. No live strategy, order or service changes are required.
