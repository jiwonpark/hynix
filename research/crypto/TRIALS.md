# Crypto research log through 17 December 2026

**No tested strategy qualified.** An account can be profitable over all three histories and still lose money in many months. The ETH hourly crossover experiment earned a small profit in some configurations with minimum orders. The six-market portfolio built from the same family of signals lost money in all three histories. Neither result supports deployment.

This log follows the research questions in order. For the original dated record see the [early journal](snapshot/chronicle.md). The [index](CATALOG.md) covers the surviving study directories. Use the [restoration instructions](README.md) to read archived code, plans and tables. Short names beginning with `swing` refer to directories under `studies/` after restoration. The calendar covers one specific release. Later experiments have separate ledgers. Older material removed before this snapshot cannot be reconstructed from the index.

## Evaluation contract

The stringent portfolio objective was to earn **at least 100% net in every complete KST month and every complete non-overlapping 30-day block** in the three histories. The earlier daily objectives were separate diagnostics. A 30-day doubling needs about 2.34% per day compounded. Even an uninterrupted +2% per day compounds to about +81.14% over 30 days.

| History | Start inclusive, KST | End exclusive, KST | Days | Full months | Full blocks |
|---|---|---|---:|---:|---:|
| Older | 2023-01-01 09:00 | 2024-12-01 09:00 | 700 | 22 | 23 |
| Middle | 2025-01-13 21:25 | 2025-12-14 21:25 | 335 | 10 | 11 |
| Recent | 2025-12-14 21:25 | 2026-12-09 21:25 | 360 | 11 | 12 |

* Start each history flat with 1,000 USDT. Carry inventory and marked equity across month and block boundaries within a history. Use BTC, ETH, SOL, XRP, BNB and DOGE USDT perpetuals with one shared 5× gross entry ceiling. The ceiling allows smaller sizes. Price moves and losses can push existing exposure above it.
* Use completed data available at decision time. Record `entry_signals` independently of orders, capacity, inventory, account state and fills. Report rejected orders separately. A raw cross can exist without a trade. A trade can close several lots. Mark remaining inventory at the end without inventing a fill.
* Base comparisons generally use a one-minute delay, 5 basis points (bp) of commission per side and signed historical funding. A 5 bp fee on each side costs roughly 10 bp of traded notional for a flat-price round trip. Later portfolios also test a five-minute delay, 10 bp fees, the two together and additional adverse price movement. Check each plan for its actual delays, price sources, fill model and drawdown marks. Several early studies used different assumptions.
* Later volume-limited runs restrict fills to 25% of printed quantity on each side per minute at the recorded side average, with order limits, steps and exposure checks. The signal must be chosen before observing that minute's fills. Thin books, queue priority, forced liquidation and market impact remain model risks.
* The 43 calendar months and 46 blocks overlap each other. Exclude partial segments from the pass counts. Preserve undefined percentages when opening equity is depleted. Failure to survive is a failed trial. These repeatedly studied histories are in-sample for strategy selection.

## 1. Short-horizon signals and the source of losses

Earlier project context includes [Tab 11 ETH validation](../../docs/tab11-eth-validation-2026-11-27.md), the [reversal transformer](../../docs/tab11-reversal-transformer-2026-11-30.md) and [Tab 12 alignment](../../docs/tab12-eth-mtf-alignment-2026-12-01.md). Keep their account conventions separate from the subsequent offline research.

The early experiments tested shorter bars, reducing entry hurdles, pooling six instruments, higher-timeframe exhaustion, early histogram turns versus zero crosses and opposite turns versus delayed exits. Stops, take profits and trailing activation and retreat levels were varied, including a 45-combination stop and trail comparison. The app's eight MACD states gave a way to count alignment across frames. Both directions were investigated. The early code is under `workspace/transitions`.

A separate study labeled local lows followed by a rise of at least 1% and the symmetric highs. The future excursion defines the label. Buying at the labeled low uses future information. The candidate signals instead need to identify the setup using the information available before a delayed fill. See `transitions/pivots/capture`. Keep the same distinction for best exits, missed profit, perfect schedules and realized losses.

The four-hour positioning studies separated the effects of funding, regime, risk vetoes and alternative exits. The decisive limitation was coverage. In `guard/REPORT.md`, April 2026 had no eligible entries even with eight days of carry-in. Granting a hindsight choice among 80 exits could not repair this. Further stop tuning on that entry set cannot resolve the gap.

## 2. Data beyond price and moving averages

The [journal](snapshot/chronicle.md) records data provenance, timing tests, rejected variants, audits and historical archive hashes. Start in `workspace/transitions/pivots/capture/predictors/research` after restoration.

| Question | Evidence and implication |
|---|---|
| Can futures premium predict convergence or pressure? | `basis`, `pressure` and `frontier` synchronized premium and underlying indices. None of 20,736 primary replays passed. Independent checks matched 14,533 shortlisted positions. A large dislocation alone did not cover execution costs reliably. |
| Do other venues lead? | `venue`, `settlement` and the KRW and stablecoin studies tested external spot moves, native funding times, local currency moves and token flows. Preserve missing timestamps and publication lags. A same-time close cannot be assumed available for a same-time fill. |
| Can order type fix high turnover? | `passive` tested 888 initial comparisons with standing orders, an adverse penetration allowance and no favorable touch on placement. These still failed. A touched limit does not establish a fill. |
| Is there an independent regime? | Deribit volatility, equity market hours, a historical spot participation basket, open interest, crowding, quarterly and inverse futures, on-chain activity and hedge legs were tested. Use the membership and timestamps available historically. No tested combination qualified. |
| Can loss vetoes and multiple fills help? | Stop recovery, delayed confirmation, staged orders, post-entry information and forecasts of bad trades sometimes removed a cluster of losses. Measure lost winners, inactivity and dependence on one exceptional date before promoting a filter. |

## 3. Forecasting, neural networks and sequential decisions

The work included supervised prediction, neural policies and sequential value calculations. The final chart strategies use deterministic rules. Model type matters when interpreting a result.

* `onebar`, `sizecall`, `recall` and related trials separated move size from direction, conditioned direction on the predicted size and tested recurring MACD information. In one first-touch study the models scored 72.80% and 88.51% for size at 1h and 4h. Direction was only 51.96% and 50.88%, with returns of −9.30 and −9.23 bp. Predicting activity was insufficient.
* `decision` tested finite-horizon Bellman policies for holding, switching and waiting, with prior-only transitions and switching costs. The journal tracks 672 scenarios and the correction of a timeframe collision. Use the corrected version. Avoid interpreting every supervised forecast as reinforcement learning.
* `swing-matching` tested 636 settings. Four-hour direction was correct on 52.53% of 48,524 nonzero funding-adjusted moves and only 46.08% of the largest tenth. Measure error weighted by the amount at risk and by realized magnitude.
* `swing-policy` added 378 normalized oscillator inputs. Trade calls rose from 6,521 to 8,056 of 8,370 decisions. Increased turnover consumed the edge. `swing-recurrent` supplied a 12-step sequence. The main returns were −16.18%, +8.13% and +25.21%. Requiring agreement reduced losing days from 586 to 327 but cut days earning at least 2% from 21 to 3. None of 120 cases gained in all three histories.

## 4. Swing trading, frequency and monthly P&L

Open `studies/swing-monthly/monthly.html` after restoring the [calendar](snapshot/history/calendar.zip). The release covers **12,976 settings**, 2,122 base settings and 317 randomized controls. The 967 distinct study and rule labels include reused baselines. Cost variants, multiple sizing choices and repeated controls must not be counted as independent discoveries.

The highest counts in the archived set were ten month doublings and ten block doublings, scored separately. For example, run `python3 -B handoff.py calendar S1167`. This setting doubled ten months and six blocks, lost 26 months and reached roughly 99.22% drawdown. The matrices include partial months and undefined returns. A strategy can rank near the top by doubling count after repeatedly losing most of its capital.

| Study | Trial and result |
|---|---|
| `swing`, `swing-horizons` | A volatility-sized four-hour pullback finished ahead across the histories but lost 19 months. A 5× version had a −88.69% worst month. Among 716 horizon settings, the lowest worst-window drawdown of the 234 targeting 5× was 70.99%. |
| `swing-slices` | An earlier six-hour exit cut losing months from 16 to 12. Losing 30-day blocks stayed at 19. Calendar boundaries mattered. |
| `swing-approach` | Buy a falling close entering the band 0–0.15% above a rising four-hour SMA24 and mirror for shorts. The 5× approach gave −100%, −87.12%, −98.41%. Waiting for a cross back with the slope still favorable gave −50.75%, −88.25%, −59.32%. Confirmation reduced activity and still lost in all three. |
| `swing-broad-transfer`, `swing-exposure` | Following a surge via the other five markets returned −53.49%, −65.55%, +796.42%. Open-interest vetoes also showed strong date dependence. Inspect the largest episode removed and report results with that date held out. |
| `swing-taker` | The faster ETH version averaged 2.57 trades per day and lost 10.36 bp per trade. A slower long-only version won 120 of 187 trades but traded once per 7.46 days. Even perfect selection among its alerts left 37 months unable to double under its exits. |

## 5. ETH app signals, scaling and partial profits

These overlapping 30, 90, 365 and 700-day replays end **14 December 2026 at 21:25 KST**. They start independently with 1,000 USDT. For the app experiments completed ETH spot candles provide the signal and perpetual prices provide simulated execution. The [MACD chart](snapshot/studies/swing-macd-day-exit/trades.html) and [results](snapshot/studies/swing-macd-day-exit/README.md) preserve the final comparisons.

1. **Default alignment.** MACD (12, 26, 9) states S2/S3/S6 vote buy and S5/S7/S8 vote sell. Fresh agreement on 5m, 15m, 1h and 4h opens a position. Opposite agreement reverses it. Mixed states hold. The 5× baseline gained 115.62% over 30 days but lost 94.21% over 365 days and 99.89% over 700. See `swing-defaults` and `swing-macd-protection`. Only one of 125 protection variants made money over the year (+2.02% with 74.99% drawdown). All lost over 700 days.
2. **Retain a fraction in the daily direction.** In `swing-macd-slices` a rising daily histogram permits buying 1.1 units and taking profit on 1.0. Falling mirrors the short. Of 705 partial exits, 684 were profitable. Remainders turned 265 of those into losing lots. The first exits earned 926.93 USDT, the remaining pieces lost 357.89 and lots without a partial exit lost 1,523.44. The result was −95.44% over the year. Count entire positions as well as successful payouts.
3. **Make 1.0 the smallest order.** `swing-macd-hundredth` and `swing-macd-minimum` reduced the extra to 1% and respected tradable steps. Carry fractional sizing intent until tradable. The first take-profit rule checked +0.20% net on entry value. Remaining lots closed on a daily direction change. One test recorded 846 signals and 795 fills, with 46 blocked because four lots were awaiting profit and five by the minimum.
4. **Enter every aligned candle.** `swing-macd-frequency`, `swing-macd-hour-exit`, `swing-macd-five` and `swing-macd-day-exit` changed fresh alignment to repeated minimum additions every qualifying 5m close, added the daily vote and compared exit definitions. Holding all else equal, losing hourly agreement returned +2.61% over a year. Losing daily agreement returned −14.02%. Exiting when the four-hour vote left the held direction returned +11.65% with 16.01% drawdown. One short contributed 113.38 USDT, about 97% of net gains. The latter rule's 700-day result fell from +0.94% to −4.81% under joint fee and latency stress.
5. **Portfolio and leverage drift.** The same four-hour exit on the six assets returned +15.91%, −68.01%, +33.92%. The daily exit returned +193.59%, −83.81%, −62.12%. The latter reached 13.27× after price moves in the middle history. In `swing-trim-floor` closing fully when a mandatory small reduction could not trade shortened the longest excursion above 5× from 2,724 to three minutes. None of 255 tests passed.

## 6. Adjacent moving-average crosses

**Fixed rules, long and short.** The [hourly replay](snapshot/studies/swing-ma-crosses/trades.html) compares SMA2/4, 4/8, 8/16, 16/32, 32/64, 64/128 and 128/256. A strict change from below to above goes long. The opposite goes short. Retain the previous strict side through equality. The chart draws the interpolated intersection. The confirming close determines when the event is known. The MACD pane provides context only.

The [ETH study](snapshot/studies/swing-ma-crosses/README.md) separates feeds, intervals, durations, pairs and execution modes. Reversal closes the pair's existing lot before attempting the opposite. Scaling offsets opposing signals and reduces the newest opposing lot first. The 20 USDT mark minimum rounds up to a 0.001 ETH step, with a delayed execution recheck. The 5× ceiling is rarely binding at this size. Drawdown uses fills and five-minute marks. Intrabar losses can be larger.

* The release contains 327,028 cross events, 560 independent pair accounts and 11,760 period rows. The [stress table](snapshot/studies/swing-ma-crosses/stress.csv) covers 140 histories. Separate pair balances cannot be summed into a single portfolio.
* On hourly spot signals over 365 days, 2/4 returned −4.44%. The strongest hourly result was **128/256 at +1.45%**, with 0.62% drawdown, 15 wins in 35 closed trades, four losing months of 11 and five losing blocks of 12. It returned +1.34% with five-minute delay and 10 bp per side. Only 64/128 finished positive in all four overlapping hourly windows. It lost seven of twelve blocks over the year.
* The four-hour 64/128 pair earned about +1.86% over 365 days on 14 closed trades. Such small samples and ex-post pair selection give little evidence about future returns.

The [six-market experiment](snapshot/studies/swing-cross-portfolio/README.md) used perpetual signals, persistent votes and target weights. It recorded 1,939,636 native crosses on five intervals. At four-hour boundaries plus five minutes, 35 votes per market were grouped into 25 distinct elapsed spans. The primary rule combined a strong slow trend (absolute score at least 0.5) with an opposing fast pullback. It kept the preferred direction until the slow vote became neutral or reversed.

Across nine variants, five execution cases and three histories the [period ledger](snapshot/studies/swing-cross-portfolio/periods.csv.gz) has 4,005 rows. The primary rule returned **−80.42%, −87.03% and −59.92%**, with 97.69% maximum drawdown. It doubled four months and four blocks, lost 29 of each and won 115 of 495 closed episodes. Waiting for a rebound did not repair the result. This test did not isolate the hourly pair signals across all six coins.

## 7. Alternatives and physical limits on growth

The following comparisons are useful controls for a successor. Read the referenced files in the restored study tree. Returns are in older, middle, recent order.

| Source | Method | Net returns | Worst drawdown | Period results |
|---|---|---|---:|---:|
| `swing-signal-capacity/strict.md` | Market and risk agree, check current permission before each increase | +47.15%, +15.77%, +54.54% | 15.20% | 17 losing months, 22 losing blocks |
| `swing-balanced-execution` | Rolling ridge estimates of future balance price and order flow | −9.92%, −4.76%, +42.87% | 23.98% | 21 losing months, 21 losing blocks |
| `swing-joint-scenarios` | Nearest historical scenarios and 233 candidate portfolios including cash | −92.18%, −29.42%, −56.08% | 96.50% | No month or block doubled |

One execution issue is worth retaining as a regression test. A smoothed target can still request an increase in an obsolete direction after the current vote changes. At 21:05 KST on 25 June 2026 an earlier short target grew large enough for a BTC lot as the four-hour signal went long. The permission check prevented the stale order. Keep the original signal stream and allow reductions.

### What hindsight ruled out

Older block 22 runs from 22 September to 22 October 2024 at 09:00 KST. After 21 required doublings the account must start this block with at least **2,097,152,000 USDT** and earn at least that much again. Any constraint derived below applies only with its stated starting equity, execution prices, costs, market set and participation assumptions.

1. `swing-side-prints/capacity.md` allows perfect information, fractional inventory, inherited positions and relaxed leverage. With the printed-side and open-interest limits, the target needs at least 90.09% of the resulting gain ceiling. `swing-signal-capacity/charges.md` requires at least 37.93 billion USDT of turnover in this block at 5 bp.
2. With mandatory reductions when direction is unsupported, choosing a single market at four-hour decisions or imposing equal per-market limits also restricts growth. See `swing-joint-scenarios/breadth.md` and `swing-balanced-execution/weights.md`. Even hindsight switching among all nine [moving-average portfolio signals](snapshot/studies/swing-cross-portfolio/bounds.csv.gz) under their reduction rules supported at most 923.43 USDT of starting capital for this target. Resizing those same permissions cannot bridge the gap from 1,000 USDT.
3. The [overlapping October calculation](snapshot/studies/swing-drawdown-cost/README.md) jointly enforces the block and the October calendar doubling. Starting at 1,000 USDT requires a decline exceeding 5.10% at 5 bp per fill, or 5.60% at 10 bp, in at least one of six specified intervals. The 5.15% and 5.65% cases remain unresolved. The [certificates](snapshot/studies/swing-drawdown-cost/results.csv) and small exhaustive checks are included. This is a necessary historical loss under the model. It does not establish a minimum achievable drawdown, a profitable trading strategy or universal impossibility.

## 8. Where to resume

**Completed through the overlapping October bound. Proposed next experiment, still unrun, is `swing-relative-hours`.** The ETH pair replays and the six-market aggregate do not answer whether isolated hourly pairs work across the same shared portfolio. No result should be attributed to this proposal.

1. Restore to a new location. Verify original data hashes before relying on the external minute tapes. Start with the [ETH signal generator](snapshot/studies/swing-ma-crosses/cross_data.py), [portfolio vote code](snapshot/studies/swing-cross-portfolio/span_votes.py) and [portfolio replay](snapshot/studies/swing-cross-portfolio/replay_cross.py). The [prior plan](snapshot/studies/swing-cross-portfolio/plan.md) documents different decision times and sizing.
2. Freeze the new plan before inspecting returns. Test each adjacent hourly pair separately across all six perpetuals under the original shared account. Keep the raw-direction control. If exploring relative strength, define the market component, hedge and financing inputs using only earlier information. Predeclare sizing, order priority, fee stress, funding availability, delays, missing-data policy, warmup and reduction rules.
3. Recompute a sample of events from truncated input and verify agreement with the overlapping ETH perpetual series. Check that changing balances and order filters leaves every entry signal identical. Reconcile fills, fees, signed funding, open marks and all 89 complete period results independently. Report signal counts, realized trades per day, win rate, net per trade, tail losses, time above the leverage ceiling and concentration by date and instrument.
4. Keep a new, dated directory with the design, data snapshot IDs, source revision, parameter table, exact commands, results and a failure analysis. Evaluate a frozen candidate on untouched forward data before any live consideration. Do not optimize again on the same evaluation sample and call it independent.

The [handoff guide](README.md) separates portable checks from work that needs the external market archive. No account access is needed for this research.
