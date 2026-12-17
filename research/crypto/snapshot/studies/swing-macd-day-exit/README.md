# ETH · Moving the 5/5 exit from one hour to one day

**Fixed MACD rules, no reinforcement learning (RL) or neural network (NN).** A minimum order is added on every completed 5m close where the latest completed 5m, 15m, 1h, 4h and daily app votes agree. The main test closes the entire position at the first completed daily vote that turns neutral or opposite. A change in the hourly vote pauses additions until the five agree again. The decision uses the daily close at 09:00 KST. The base fill is at 09:01.

[Interactive chart and P&L distribution](trades.html) · [Largest loss](trades.html#289) · [Monthly returns](months.csv) · [30-day blocks](blocks.csv) · [Same entries under both exits](matched.csv) · [All configurations](comparison.csv)

## Full-window position size

The **Scale in & out** overview spans the full selected period, initially 365 days from December 14, 2025 to December 14, 2026 KST. Switch between ETH held and lots held. Green above zero shows long exposure and red below zero shows short exposure. Each step reflects a simulated fill. One exit closes all lots in that position. The daily rule shows 1,293 entries and 58 exits. The last 17 lots remain open at +0.241 ETH. Marking them at the end of the replay does not create an exit.

The overview and all five candle charts open on ETH spot, the source of the MACD votes. The price selector can switch all charts to ETHUSDT perpetual prices. The simulated orders always use the perpetual to support long and short positions. Equity starts at 1,000 USDT, marks open positions, deducts commissions and applies signed funding at settlement. A feed choice changes displayed candles and moving averages only. Trade markers use simulated perpetual fill prices. At a fill between spot closes, the spot readout shows the last completed 5m close.

Price, spot MACD, net equity and position size share the same timeline. Scroll up or pinch out to zoom at the pointer. Drag when zoomed, scroll horizontally, or use Shift + wheel to pan. Drag across the full view or Shift + drag to select a time range. Drag the right price axis to adjust its vertical scale. Double-click the axis to restore automatic scaling or the plot to restore the full period. **Fit position** centers the selected position. The shaded area in the full view shows the detail window.

**Auto interval** switches between the five strategy timeframes as the visible range changes. Choose 5m, 15m, 1h, 4h or 1D to keep a fixed interval for candles and MACD. The blue MACD line, orange signal and green or red histogram use completed spot candles even when the price pane shows the perpetual. Hover on MACD to snap to a completed bar. At a fill the values come from the latest completed candle at that time. Edge price candles can be partial. At very high densities a pixel can cover multiple bars. Equity includes every five-minute mark and fill. The price and equity percentage changes refer to the start of the selected period.

**MA7, MA24 and MA60** show simple averages of the last 7, 24 and 60 completed closes from the selected price feed and candle interval. Click a colored value to toggle its line on the overview. A dashed segment holds the last completed value through a partial candle. These overlays leave the MACD votes and simulated trades unchanged.

**All fills** shows the simulated perpetual trades on the price pane. Right-pointing green outlines open or add to a long, and red outlines open or add to a short. Left-pointing arrows close a position, green to buy back a short and red to sell a long. The arrow tip is anchored at the fill time and perpetual price, including when spot candles are displayed. Repeated additions at the same screen location can share an outline until you zoom in. **Positions only** keeps the first fill and exit of each position. **Hide trades** clears the price overlay.

Hover or tap an entry to inspect its quantity, perpetual price, time in KST and net result after commissions and signed funding. Closed lots have a translucent P&L triangle, green for gains and red for losses. A single exit marker groups the lots closed together and shows their total net result. Its triangles use each lot's result. A lot still open at the end has a marked result with no exit. Selecting an arrow keeps the current zoom. Use **Fit position** to center the trade. The separate signal strip counts qualifying candles, including those without a fill.

[Desktop example](trades-1280.png) · [Phone example](trades-390.png) · [Marker checks](verify_trades.py)

Hover over price or equity to inspect dates even when flat. Hover over positions to snap to fills. Select a fill, a peak or the arrows to see the size before and after the trade. The browser checks hourly equity against the saved account history. The [five-minute audit](check_overview.py) rebuilt 3,754,124 equity samples across both interactive charts and all exit settings. Each sample matched the simulation within 0.000001 USDT.

## Five votes to enter and four to exit

**Fixed MACD rules with no reinforcement learning (RL) or neural network (NN).** The same five spot timeframes must agree on every entry. I compared four interpretations of the exit using one-minute delayed perpetual fills, 0.05% fees per side and signed funding. All eight base rules in this chart use identical ETH entry times, directions, sizes and prices. All exits close the full position. Each duration below is a separate overlapping historical replay ending December 14, 2026 at 21:25 KST. The 5× limit applies only at entry.

| Exit rule | 30 days | 90 days | 365 days | 700 days | 365-day max drawdown | Profitable closed positions over 365 days |
|---|---:|---:|---:|---:|---:|---:|
| [4h vote leaves the held direction](trades.html#fourHour) | −1.95% | −0.08% | +11.65% | +0.94% | 16.01% | 21 / 142 |
| [Agreement falls to four or fewer](trades.html#lostOne) | −0.15% | −0.75% | −1.71% | −4.48% | 2.13% | 79 / 569 |
| [Fewer than four votes still agree](trades.html#fourLeft) | +0.29% | −0.18% | −1.26% | −5.04% | 2.20% | 59 / 381 |
| [Four or more oppose the position](trades.html#fourAgainst) | −6.86% | −0.26% | +1.79% | −25.30% | 30.57% | 11 / 100 |
| [1h vote leaves the held direction](trades.html#hour) | −1.45% | −2.51% | +2.61% | −0.57% | 5.82% | 31 / 222 |
| [Daily vote leaves the held direction](trades.html#day) | −7.15% | −2.71% | −14.02% | −29.75% | 46.24% | 9 / 58 |

A neutral vote ends agreement but supplies no vote against an existing position. The 4h rule checks the newest completed four-hour vote. The count rules check every completed five minutes. Each new 5/5 alignment adds a minimum order on every eligible 5m close, even if the prior bar was also aligned. The 365-day comparison had 1,301 entry signals, 1,293 fills and 637 long additions. A single exit can close many lots. The 4h rule gained 146.08 USDT in price movement, paid 27.58 in fees and 1.97 in net funding, and ended at 1,116.53 USDT. Seven of its eleven complete KST calendar months lost money. Its highest entry exposure was 1.21×.

One short position accounted for 97.3% of the annual net gain. Position #19 accumulated 80 lots from February 4 at 21:31 until February 6 at 09:21 KST, then closed at 13:01. Its net was +113.38 USDT. The other 141 positions together made +3.14 USDT. To inspect it, select **4h direction changes**, then lot **#209** and **Fit position**.

The four-hour result was sensitive to the period. Five-minute latency and 0.10% commissions per side together gave +9.34% over the year and −4.81% over 700 days. Across the three shared six-market accounts, the same 4h exit gave +15.91%, −68.01% and +33.92% at base costs. It lost 28 of 43 complete months and 26 of 46 30-day blocks. None doubled. All these samples were previously studied. Execution ignores order-book impact and liquidation.

[Monthly net returns for all exits](exit_months.csv) · [30-day returns for all exits](exit_blocks.csv) · [Four new exits](compare_exits.py) · [Account results](exit_accounts.csv) · [Calendar and 30-day outcomes](exit_periods.csv.gz) · [Scrolled candles](exit-4h.png) · [Zoomed positions](exit-votes.png). The new checks covered 140 simulation histories and 3,260 periods. They calculated the first qualifying exit after each simulated entry from completed votes, checked when a fill could first execute and rebuilt equity independently for each ETH replay and the base shared portfolios.

## Results after trading fees and funding

ETH spot signals trade the ETHUSDT perpetual. The overlapping periods end December 14, 2026 at 21:25 KST. All four exit rules used identical entry times, prices and quantities for ETH. Drawdown includes adverse one-minute prices across all open lots.

| Window | Lots | Hourly exit | Daily exit | Hourly drawdown | Daily drawdown | Any daily code change | Opposite day only |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30 days | 78 | −1.45% | −7.15% | 1.92% | 8.52% | −4.13% | −6.08% |
| 90 days | 248 | −2.51% | −2.71% | 3.54% | 12.15% | −0.91% | −3.25% |
| 365 days | 1,293 | +2.61% | −14.02% | 5.82% | 46.24% | −14.08% | +10.31% |
| 700 days | 2,765 | −0.57% | −29.75% | 9.49% | 51.93% | −19.24% | −33.85% |

The daily exit lost money across all four ETH windows. Waiting for a strictly opposite daily vote made money in the year but suffered 42.48% drawdown. It lost 33.85% over 700 days.

### Why the year deteriorated

The hourly rule held the median closed lot for 130 minutes. The daily rule held it for 3,270 minutes, or 54½ hours. A total of 1,287 lots stayed open longer and six closed earlier. The time of exit can be earlier when the daily vote changes while the hourly vote still supports the position. Peak entry leverage rose from 0.67× to 2.02×. The maximum position contained 107 lots.

Three positions accounted for 166.14 USDT of the 166.35 USDT deterioration. This comparison groups the original hourly fills by the positions they formed under the daily rule. It is a retrospective diagnostic.

| Daily position | Direction | Lots | First fill to last exit, KST | Net with hourly exit | Net with daily exit |
|---|---|---:|---|---:|---:|
| [7](trades.html#289) | Long | 56 | Feb 18–24, 2026 | +0.59 | −74.86 |
| [8](trades.html#345) | Short | 18 | Feb 24–26, 2026 | +0.61 | −46.49 |
| [16](trades.html#452) | Long | 39 | Mar 24–27, 2026 | −0.80 | −44.39 |

The 365-day account fell from 1,000 to 859.78 USDT. Price moves cost 107.08 USDT, fees 27.49 and net funding 5.65. The [first lot of each position](effect.csv) made 0.98 in aggregate, while the additions lost 141.20. Nine of 11 complete calendar months lost money. A five-minute lag returned −13.53%, doubled fees −16.77%, both −16.26%, and adding 5 bp adverse execution per fill returned −16.77%.

### Reading the distribution

The P&L histogram covers the entire selected period and exit rule, independently of chart zoom. Select **Positions** for the sum across every lot in a closed position or **Entry lots** for individual fills. Each result includes commission and signed funding. The horizontal range is in USDT or percentage of original entry notional. For a position the denominator is the sum of entry notionals. The vertical scale is either count or total net USDT in each range. The striped end bars include all outliers. Select a bar to inspect its largest absolute result, then use the range arrows to examine other trades. The selected lot can be profitable even if its position lost money.

Of 58 closed daily positions in the ETH year, nine won and 49 lost. Realized P&L was −132.39 USDT. The 17 lots still open in the last position contributed another −7.83 at the final mark. The histogram excludes open inventory and shows it separately. Of 1,276 closed lots, 411 were profitable. A position's median net result was −3.90 USDT.

## Method and six-coin results

Each timeframe uses the most recent 249 completed closes. MACD is EMA12 minus EMA26, its signal line is EMA9 of MACD and the histogram is the difference. S2, S3 and S6 vote BUY when the histogram is flat or rising and at least one of the histogram or signal line is nonnegative. S5, S7 and S8 vote SELL when the histogram is falling and either value is negative. S1 and S4 are neutral. Five BUY votes add long and five SELL votes add short. Signals do not depend on positions or account limits. There is no fixed profit target or stop.

Use the [existing signals](../swing-macd-five/entry_signals.csv.gz) and [minimum order sizing](../swing-macd-five/README.md). Round a 20 USDT ETH minimum up in 0.001 ETH steps using the prior completed minute mark. Accumulate the 1% extra by coin and direction until a whole quantity step can be filled. Recheck the minimum at execution. Use a December 17, 2026 filter snapshot, 0.05% commission per fill, signed funding and one minute of execution delay in the base case. Earlier funding marks include the archive's documented replacements. The entry cap is shared across markets. After entry, price and equity changes can push exposure above 5×. There is no liquidation, order book or price impact model. All histories have been used for prior research.

The shared perpetual account uses BTC, ETH, SOL, XRP, BNB and DOGE perpetual candles and fills. Each starts with 1,000 USDT. The primary daily exit passed **one of 43 complete KST months and three of 46 full 30-day blocks**. The two tests overlap. The required monthly doubling failed.

| Window in KST | Return | Max drawdown | Losing months | Losing blocks |
|---|---:|---:|---:|---:|
| Jan 1, 2023 09:00 – Dec 1, 2024 09:00 | +193.59% | 49.04% | 13/22 | 11/23 |
| Jan 13, 2025 21:25 – Dec 14, 2025 21:25 | −83.81% | 94.33% | 4/10 | 9/11 |
| Dec 14, 2025 21:25 – Dec 9, 2026 21:25 | −62.12% | 91.25% | 6/11 | 6/12 |

The middle daily account reached 13.27× exposure relative to remaining equity after market moves. The opposite-only daily alternative exhausted its middle account in all four stress scenarios. Subsequent periods starting at zero have no defined return and fail validation.

In the CSV files, day is the main daily exit, hour the hourly comparison, state closes on any 1D state number change, and opposite waits for a reversed 1D vote. The independent replay checked 56 paths and 313,829 lot endings or final marks, alongside 140 account records and 3,260 period records. The [desktop](view1120.png) and [phone](view390.png) chart checks covered all eight exit rules and every window, both groupings, units and bar metrics. Use `bash run.sh verify` with the archived dependencies. Offline only.

[Protocol](protocol.md) · [ETH lots](eth_lots.csv) · [All positions](positions.csv.gz) · [Six-coin lots](portfolio_lots.csv.gz) · [Assets and sides](by_asset.csv) · [Account records](accounts.csv) · [Stress periods](periods.csv.gz) · [Audit](audit.csv)
