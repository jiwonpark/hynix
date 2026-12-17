# ETH adjacent moving-average crosses

**Fixed rules with no reinforcement learning (RL) or neural network (NN).** This study compares simple moving averages of completed ETHUSDT closes. The default uses ETH spot and simulates trades on the ETHUSDT perpetual. The chart can instead use perpetual prices for its signals. MACD appears for context only.

[Interactive chart](trades.html) · [Signal counts](counts.csv) · [All signals](entry_signals.csv.gz) · [Returns by interval](results.csv) · [Monthly returns](months.csv) · [Previous MACD chart](../swing-macd-day-exit/trades.html)

## Reading the chart

The replay opens on hourly candles with MA2/4 selected. Choose any of the seven independent tests to see that pair's two averages, crossovers, fills and equity. The comparison follows the window, interval, price source and execution mode. Choose **All 7 combined** to put the signals into one account. The comparison still shows each separate test. The interval selector changes the replay. The five synchronized charts below it show the same dates at different resolutions. Each lower chart shows its own local crosses when zoomed in. The selected trade overlaid on them always comes from the replay interval.

A short average moving from below to above the longer average gives a golden cross ▲. A move from above to below gives a death cross ▼. An exact tie retains the last strict side. The first close on the other side confirms the change. Markers sit at the estimated line intersections between consecutive closes. Signals are timestamped at the confirming close, including if that close is the end of the sample. The first evaluation uses pre-window history.

The pair selector reruns the strategy with one or all pairs. Direction filters, MA legend buttons and zoom change only what is displayed. Expand **Cross history** for timestamps, prices and actions. Choose a timestamp to inspect a cross. The CSV button includes all displayed events for the whole replay window, even where several symbols occupy one pixel. The entry and exit outlines show the simulated perpetual execution prices. The shaded triangle on a closed lot uses its net result for the color.

## Execution rules

- **Reverse each pair** starts flat with one independent position per pair. A golden cross opens a long, and a death cross opens a short. An opposite signal closes the pair's lot and attempts the other direction. Different pairs may hold opposing lots. All closes at a given time precede new entries.
- **Scale in & out** offsets simultaneous opposite signals one for one. Each remaining signal closes one newest opposite lot, or opens a minimum-sized lot in its direction. A single signal cannot both close and reopen. Simultaneous orders are processed shortest span first.
- **Signals only** leaves the full signal history visible without simulated trades. The signal stream is computed independently of execution in every mode.

Every replay starts with 1,000 USDT. New lots use a 20 USDT mark minimum rounded up to a multiple of 0.001 ETH at the decision, rechecked at execution. Trades use the historical perpetual minute open one minute after confirmation if there is a print. Gross exposure on entry is capped at 5× equity after the entry fee. Each fill costs 0.05%. The ledger applies signed historical funding to inventory carried into settlement. The final perpetual close marks open inventory with no fictitious exit or exit fee. Net exposure can hide offsetting lots. Drawdown uses fills and five-minute closes. The simulation omits slippage, order-book impact, liquidation and intrabar drawdown.

## Hourly ETH · one account per pair

Use a completed hourly ETH spot close to identify a cross. Start flat, buy on an upward cross, sell short on a downward cross and reverse on the opposite cross. Each row uses its own 1,000 USDT account, minimum lot size, perpetual execution, signed funding and a 5× entry ceiling. The 365-day window ends December 14, 2026 at 21:25 KST. Win rate includes closed trades only. Returns include the final open position.

| SMA | Signals | Long / short entries | Closed | Win rate | Net return | Max drawdown | Net at 5m delay and 10 bp |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2/4 | 2,532 | 1,263 / 1,264 | 2,526 | 29.61% | −4.44% | −4.98% | −10.28% |
| 4/8 | 1,278 | 638 / 638 | 1,275 | 31.22% | −2.14% | −2.69% | −4.98% |
| 8/16 | 656 | 326 / 325 | 650 | 32.15% | −0.29% | −1.17% | −1.77% |
| 16/32 | 303 | 150 / 152 | 301 | 33.55% | +0.25% | −1.71% | −0.30% |
| 32/64 | 163 | 82 / 81 | 162 | 30.25% | +0.28% | −1.07% | −0.04% |
| 64/128 | 83 | 42 / 41 | 82 | 40.24% | +0.71% | −1.25% | +0.52% |
| 128/256 | 36 | 18 / 18 | 35 | 42.86% | +1.45% | −0.62% | +1.34% |

The 128/256 pair made 14.50 USDT net, with 12.55 USDT from shorts and 1.96 USDT from longs, rounded separately. It won 15 closed trades, lost money in four of 11 complete KST calendar months and five of 12 complete 30-day blocks. Its best full month returned +0.59% and its worst returned −0.36%. A new account trading just the final 30 days returned −0.03%. Only 64/128 was profitable over each of the 30, 90, 365 and 700-day hourly windows. These windows overlap and the pairs were compared after seeing the results.

## Across intervals

Each cell gives the spot-signal reversal account's 365-day net return in percent. All times refer to completed bars. Independent outcomes cannot be added to infer the result of a shared account.

| SMA | 5m | 15m | 1h | 4h | 1D |
|---|---:|---:|---:|---:|---:|
| 2/4 | −63.76 | −21.53 | −4.44 | −0.76 | +0.07 |
| 4/8 | −33.15 | −10.01 | −2.14 | −0.20 | +1.18 |
| 8/16 | −15.09 | −6.24 | −0.29 | −0.14 | +1.75 |
| 16/32 | −7.99 | −3.33 | +0.25 | +0.28 | +1.14 |
| 32/64 | −3.85 | −0.82 | +0.28 | +1.49 | +0.76 |
| 64/128 | −2.91 | +0.53 | +0.71 | +1.86 | −1.61 |
| 128/256 | +0.004 | −0.004 | +1.45 | +0.77 | −0.45 |

The highest 365-day return was +1.86% on the four-hour 64/128 pair, with 14 closed trades. The daily 8/16 pair had the strongest 700-day return at +3.34%. The returns depend on the window. Neither comparison establishes a future edge.

[All 560 individual accounts](pairs.csv) · [KST months and 30-day blocks](pair-periods.csv) · [Delay and fee tests](stress.csv) · [Stress by period](stress-periods.csv)

The stress test covers all 35 spot reversal settings over 365 days. It keeps every signal fixed, changes execution delay from one to five minutes, doubles commission from 5 to 10 basis points per fill and tests both changes together. Delayed entries use the original decision quantity and recheck the execution minimum. Each interval has its own source candles. A five-minute execution delay leaves the signal interval unchanged.

## All seven pairs in one account · ETH spot signals over 365 days

These reused historical windows end December 14, 2026 at 21:25 KST. The combined reversal replay includes both directions, marked open inventory, fees and funding. Win rate counts closed lots only.

| Interval | Golden | Death | Simulated entries | Closed lots | Won | Return | Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1D | 99 | 100 | 199 | 192 | 36.46% | +2.84% | −3.46% |
| 4h | 613 | 613 | 1,224 | 1,217 | 33.44% | +3.30% | −5.98% |
| 1h | 2,526 | 2,525 | 5,038 | 5,031 | 30.87% | −4.18% | −8.15% |
| 15m | 10,029 | 10,030 | 20,008 | 20,001 | 26.72% | −41.40% | −41.58% |
| 5m | 29,745 | 29,747 | 47,346 | 47,346 | 23.11% | −99.61% | −99.61% |

The five-minute replay paid 999.35 USDT in trading fees. The extra turnover was particularly expensive. At the daily interval the scale-in variant returned +2.22% with −2.36% drawdown and a 30% win rate. These are retrospective simulations over previously examined dates.

## Verification

Run `bash run.sh verify` to verify saved files. Run `bash run.sh check` to rebuild the chart from the bundled archive and compare the saved browser observations against independent crossover and account calculations. The browser test `bash run.sh browser` uses an isolated, offline Chrome profile on macOS. To repeat the original archive extraction with the source research tree available, run `bash run.sh sources`.

The independent check verifies all 327,028 events across two feeds, five intervals and seven adjacent pairs, including ties, confirmation timestamps and directions. It also checks the 280 grouped count records and compares the browser's net equity, trades, drawdown and win rate with an integer-quantity cash ledger. The browser compared all 560 individual accounts across two feeds, five intervals, four windows, two trading modes and seven pairs to the independent Python results. The 365-day monthly file includes partial December periods flagged in the last column. The pair files flag partial months and trailing 30-day blocks. The [separate stress calculation](robustness.py) uses the original minute data and checks 35 baseline accounts. Run `bash run.sh recheck` with the source research tree to repeat it. The tests use existing research data, with no live orders.
