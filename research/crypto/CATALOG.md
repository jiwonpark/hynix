# Study and source index

Each row groups files from the corresponding directory in the [handoff](README.md). Use `python3 handoff.py find NAME` to see individual paths and storage locations. Use `python3 handoff.py restore /path/to/new-folder` to unpack them. The archived reports sometimes refer to larger supporting files kept externally.

Counts refer to files in the snapshot. A trial may appear in several tables. A shared strategy implementation can produce many trials. Historical copies and repeated controls do not count as independent evidence.

## Later studies and visualizations

| Directory | Code | Notes | Tables | Starting point |
|---|---:|---:|---:|---|
| `.` | 0 | 1 | 0 | Offline strategy research |
| `delay-risk` | 17 | 5 | 0 | Separating direction, coverage and size |
| `direction-reliability` | 4 | 2 | 1 | Calibration decisions before pricing the portfolios |
| `entry-capacity` | 5 | 2 | 0 | Verification of the leverage and turnover bound |
| `forecast-attribution` | 0 | 0 | 1 | `rates.csv` |
| `incremental-evidence` | 16 | 7 | 1 | Follow-up on clustered calls |
| `inventory-capacity` | 0 | 0 | 1 | `source_checks.csv` |
| `korean-markets-study` | 0 | 1 | 0 | Can independent won exchanges distinguish local noise from a move in the perpetuals? |
| `minute-shocks` | 13 | 6 | 0 | How much could each forecast component improve? |
| `next-candle-jumps` | 7 | 1 | 0 | `plan.md` |
| `one-candle-macd` | 0 | 0 | 1 | `rates.csv` |
| `retest-study` | 1 | 0 | 0 | `fills.py` |
| `shock-forecast` | 0 | 0 | 1 | `rates.csv` |
| `staged-study` | 41 | 1 | 0 | Multi-fill capacity and causal portfolio tests |
| `swing` | 8 | 3 | 10 | Swing trading across six perpetual futures |
| `swing-activity` | 16 | 5 | 36 | Trading on changes in market activity |
| `swing-activity-exit` | 16 | 5 | 21 | Does a new trading activity leader signal a good exit? |
| `swing-alignment-effect` | 19 | 8 | 25 | The monthly doubling test runs into a turnover limit |
| `swing-approach` | 16 | 2 | 14 | Entering near SMA24 or waiting for a cross |
| `swing-attribution` | 12 | 5 | 26 | When the position file appears to predict the next candle |
| `swing-balanced-execution` | 13 | 7 | 19 | Do past trades reveal a better price for the next day? |
| `swing-barrier-time` | 6 | 2 | 7 | Does the time between opposite price moves help? |
| `swing-broad-transfer` | 19 | 12 | 29 | A surge in one coin gave an unreliable signal for the other five |
| `swing-bursts` | 15 | 7 | 22 | ETH · Which repeated entries are worth taking? |
| `swing-cadence` | 8 | 5 | 26 | Can we trade a predictable burst of buying or selling? |
| `swing-capacity` | 14 | 5 | 23 | Can the six coins earn 2% every day? |
| `swing-cascades` | 22 | 8 | 55 | When the other coins agree |
| `swing-cash-cost` | 22 | 3 | 38 | When futures and Korean spot markets disagree |
| `swing-cash-direction` | 16 | 8 | 21 | Can cash markets identify the direction of the next big move? |
| `swing-clock` | 2 | 1 | 9 | Does taker demand repeat at the same time of day? |
| `swing-confirmation` | 16 | 3 | 27 | From signal to fill |
| `swing-cross-portfolio` | 5 | 2 | 14 | [Do moving-average pullbacks help a six-market portfolio?](snapshot/studies/swing-cross-portfolio/README.md) |
| `swing-crossings` | 15 | 5 | 25 | Which intraday swing to trade? |
| `swing-days` | 7 | 1 | 1 | Swing research · +2% net per day |
| `swing-decision` | 16 | 6 | 19 | ETH · Does waiting improve the entry? |
| `swing-defaults` | 13 | 4 | 9 | ETH · Entry and exit at full MACD alignment |
| `swing-defer` | 15 | 2 | 24 | Can we reach 2% net each day by waiting for a better trade? |
| `swing-denominations` | 6 | 3 | 28 | Does a round price in Korea predict the next global move? |
| `swing-discovery` | 12 | 4 | 45 | Do some markets reveal lasting price changes first? |
| `swing-drawdown-cost` | 5 | 2 | 1 | [How much drawdown does the October overlap require?](snapshot/studies/swing-drawdown-cost/README.md) |
| `swing-duration` | 30 | 3 | 31 | Holding through the next signal and trading relative funding |
| `swing-entries` | 12 | 7 | 29 | Swing entries, exit timing and the monthly target |
| `swing-eth` | 7 | 3 | 6 | ETHUSDT only · Quick profits after costs |
| `swing-events` | 15 | 6 | 31 | Price-triggered swing trading across six coins |
| `swing-exercise` | 13 | 6 | 13 | ETH · Can better exits get us to a double every month? |
| `swing-exits` | 12 | 8 | 35 | Swing trading with a learned exit |
| `swing-exposure` | 13 | 8 | 26 | ETH · Does open interest help avoid losses? |
| `swing-extremes` | 21 | 8 | 40 | ETH · More trades after a break of the previous hour’s range |
| `swing-fill-risk` | 11 | 3 | 20 | ETH · Can we avoid large losses? |
| `swing-footprint` | 11 | 5 | 16 | ETH · Timing, trading frequency and losses |
| `swing-horizons` | 13 | 7 | 31 | Swing trading across timeframes |
| `swing-inventory-cost` | 12 | 5 | 8 | Following price movement beyond the commission band |
| `swing-joint-scenarios` | 14 | 5 | 40 | Can similar past markets identify safe four-hour portfolios? |
| `swing-ladder` | 12 | 3 | 12 | ETH · Repeated entries and loss concentration |
| `swing-liquidity` | 7 | 2 | 6 | Can the six markets support +2% every day? |
| `swing-ma-crosses` | 8 | 1 | 9 | [ETH adjacent moving-average crosses](snapshot/studies/swing-ma-crosses/README.md) |
| `swing-macd-day-exit` | 13 | 2 | 16 | [ETH · Moving the 5/5 exit from one hour to one day](snapshot/studies/swing-macd-day-exit/README.md) |
| `swing-macd-five` | 9 | 2 | 10 | ETH · All five votes must agree |
| `swing-macd-frequency` | 10 | 3 | 8 | Continuous alignment and first-break exits |
| `swing-macd-hour-exit` | 8 | 2 | 7 | ETH MACD exits on a completed hour |
| `swing-macd-hundredth` | 7 | 2 | 4 | ETH · 1.01 in, 1.00 out |
| `swing-macd-minimum` | 11 | 2 | 11 | ETH · Minimum orders with 1% extra over time |
| `swing-macd-protection` | 8 | 3 | 2 | ETH · What a trailing stop changed |
| `swing-macd-slices` | 12 | 4 | 6 | ETH · Add 1.1 units, take profit on 1.0 |
| `swing-magnitude` | 10 | 2 | 14 | Does screening for a larger movement help? |
| `swing-market-curvature` | 6 | 2 | 6 | Can the size of a broad move forecast which coin will outperform? |
| `swing-matching` | 18 | 11 | 43 | Predicting price direction, move size and losses |
| `swing-monthly` | 6 | 1 | 3 | Monthly P&L for the swing studies |
| `swing-offsets` | 15 | 6 | 51 | When actual spot activity exceeds expectations |
| `swing-order` | 16 | 9 | 28 | What a high win rate concealed |
| `swing-peer-disagreement` | 17 | 9 | 26 | Peer order flow predicted move size better than direction |
| `swing-persistence` | 6 | 2 | 8 | Does recent persistence tell us when to follow price trends? |
| `swing-phases` | 24 | 8 | 27 | What happens when four MACD timeframes almost agree? |
| `swing-policy` | 17 | 4 | 43 | What the neural policy learned from 378 oscillators |
| `swing-pressure-return` | 16 | 7 | 14 | Can agreement in aggressive trading capture enough of the market? |
| `swing-prints` | 18 | 7 | 24 | ETH · Should the strategy trade more often? |
| `swing-profile` | 9 | 5 | 18 | Where did trading happen before the breakout? |
| `swing-quick` | 10 | 5 | 13 | Fast trades on six perpetuals |
| `swing-race` | 19 | 7 | 37 | ETH · When BTC moves first |
| `swing-ranks` | 12 | 7 | 34 | Do frequent price crossings create a profitable trade? |
| `swing-rebalance` | 13 | 4 | 12 | Indicator changes and regular rebalancing |
| `swing-recurrent` | 13 | 3 | 16 | Do oscillator sequences help the model choose trades? |
| `swing-reserve` | 11 | 6 | 12 | ETH · How much can repeated entries safely share? |
| `swing-resting` | 15 | 6 | 25 | Can newly supplied liquidity predict a swing? |
| `swing-retrace` | 14 | 2 | 20 | Can we recognize a bad re-entry before it happens? |
| `swing-reversal` | 5 | 2 | 3 | Can a faster exit repair 4/4 entries? |
| `swing-roundtrip` | 23 | 5 | 21 | ETH · Checking a delayed order before entering |
| `swing-scale` | 3 | 2 | 4 | Can a monthly doubling strategy fit in the market? |
| `swing-side-prints` | 13 | 3 | 12 | Can slower additions keep more of a trend? |
| `swing-signal-capacity` | 22 | 39 | 0 | Can position sizing and exits rescue the existing signals? |
| `swing-slices` | 17 | 8 | 50 | Swing trading across six coins |
| `swing-spot-leads` | 22 | 7 | 36 | Can spot buying in other coins predict a trade in the six perpetuals? |
| `swing-step-orders` | 7 | 3 | 8 | Six perpetuals · Hourly orders in tradable quantity steps |
| `swing-tail` | 14 | 5 | 29 | Can hedging or waiting for a rebound prevent the largest losses? |
| `swing-taker` | 24 | 8 | 30 | ETHUSDT · Can frequent winners survive the losses? |
| `swing-thresholds` | 19 | 7 | 22 | When a projected MACD alignment breaks early |
| `swing-trim-floor` | 8 | 2 | 9 | When the smallest reduction exceeds the necessary trim |
| `swing-turnover-transfer` | 24 | 14 | 41 | Does an activity surge on another market help avoid losses? |
| `swing-volume-balance` | 13 | 4 | 13 | Six perpetuals · What was behind the apparent gains? |
| `two-hour-pairs` | 10 | 2 | 0 | Two-hour forecasts for relative moves |

## Earlier research and data preparation

Paths are relative to `workspace/transitions/pivots/capture/predictors/research/`.

| Directory | Code | Notes | Tables | Starting point |
|---|---:|---:|---:|---|
| `.` | 25 | 2 | 9 | Search for a strategy that doubles equity every 30 days |
| `analog` | 5 | 1 | 4 | Can the price path choose the day, direction and contract? |
| `avoid` | 10 | 4 | 7 | Avoiding losses in the four-hour positioning strategy |
| `basis` | 12 | 3 | 6 | Can a change in the premium pay for frequent trading? |
| `burstpath` | 16 | 3 | 20 | What happens after another coin moves first? |
| `collateral` | 28 | 8 | 24 | Does a coin-margined market reveal an edge in the linear perpetual? |
| `concentration` | 4 | 2 | 5 | Relative position size compared with account direction |
| `continuation` | 14 | 3 | 3 | Earlier exits and confirmation before entry |
| `crosskr` | 19 | 5 | 8 | Korean market signals and the size of simulated trades |
| `curve` | 27 | 7 | 31 | Delivery markets, exit timing and loss control |
| `decision` | 6 | 5 | 8 | Can a multi-step trading policy keep more of the move? |
| `defense` | 18 | 3 | 7 | Can the four-hour strategy lose less often? |
| `discharge` | 22 | 4 | 18 | Can changes in open interest identify trades to keep or skip? |
| `driver` | 16 | 7 | 18 | Where the 12-hour result came from |
| `fiat` | 17 | 6 | 11 | Can local demand for BTC and USDT improve trading outcomes? |
| `forensics` | 8 | 1 | 4 | Where the 43 losses came from |
| `frontier` | 2 | 2 | 2 | Feasibility by decision frequency |
| `guard` | 7 | 3 | 5 | Which protection actually reduced losses? |
| `hedge` | 19 | 5 | 7 | Why sizing, hedging and more trades fell short |
| `holders` | 12 | 3 | 10 | Cross-exchange account shifts and the cost of repeated stops |
| `inventoryfit` | 17 | 4 | 19 | What limits monthly doubling? |
| `ivregime` | 5 | 2 | 5 | Challenging the apparent drawdown improvement |
| `jointalloc` | 21 | 8 | 12 | Six-coin portfolio study, December 15, 2026 |
| `ladder` | 17 | 4 | 9 | Can staging and better selection get to 100% every month? |
| `localflow` | 7 | 3 | 7 | KRW turnover, taker flow and the four-hour positioning rule |
| `markets` | 11 | 3 | 13 | Can market conditions tell us when to use the four-hour positioning signal? |
| `micro` | 25 | 1 | 29 | Can six perpetuals double a shared account every 30 days? |
| `onchain` | 22 | 3 | 10 | Does blockchain activity reveal profitable trades during quiet periods? |
| `onebar` | 14 | 4 | 16 | Can one candle pay for the trade? |
| `participation` | 12 | 4 | 6 | Independent spot participation and risk after hedging |
| `passage` | 14 | 6 | 12 | How much is left after a market turn? |
| `passive` | 11 | 3 | 1 | Standing limit orders and the cost of adverse selection |
| `prefixpath` | 16 | 5 | 20 | Predicting what remains of a candle |
| `protect` | 15 | 3 | 20 | Funding and drawdown at 5× across six perpetuals |
| `recall` | 18 | 4 | 24 | Predicting the next candle’s size and direction |
| `residual` | 4 | 1 | 1 | External factor and beta hedge |
| `retest` | 22 | 5 | 8 | Retests, trade size and the capacity to compound |
| `search2` | 10 | 4 | 10 | Monthly return feasibility and alternative entry signals |
| `session` | 6 | 2 | 1 | Trading around US session events |
| `settlement` | 1 | 1 | 5 | Directional movement around the eight-hour funding boundary |
| `sizecall` | 10 | 3 | 18 | Forecasting the size and direction of the next candle |
| `tempo` | 19 | 8 | 21 | Can relative trading activity and time of day improve monthly returns? |
| `touchrisk` | 15 | 7 | 19 | Which price level will be reached first? |
| `tradable` | 14 | 4 | 18 | Predicting the return left after entry |
| `unwind` | 17 | 7 | 20 | Can inferred position pressure prevent losses? |
| `venue` | 12 | 4 | 6 | USD spot signals and funding timing |
| `volindex` | 6 | 2 | 4 | Options volatility and the monthly return target |
| `warn` | 12 | 5 | 13 | Can a large-move warning prevent losses? |

## Initial experiments

Paths are relative to `workspace/`.

| Directory | Code | Notes | Tables | Starting point |
|---|---:|---:|---:|---|
| `.` | 13 | 0 | 3 | `amend.py` |
| `previous` | 3 | 0 | 0 | `allcheck.py` |
| `transitions` | 6 | 0 | 4 | `audit_sequences.py` |
| `transitions/allin` | 4 | 0 | 2 | `audit.py` |
| `transitions/pivots` | 8 | 0 | 2 | `assemble.py` |
| `transitions/pivots/capture` | 6 | 0 | 3 | `assess.py` |
| `transitions/pivots/capture/predictors` | 9 | 0 | 9 | `audit.py` |
| `transitions/pivots/capture/predictors/early` | 8 | 0 | 6 | `bundle.py` |
| `transitions/small` | 3 | 0 | 3 | `cost_check.py` |
| `transitions/win` | 5 | 0 | 1 | `audit.py` |
| `transitions/win/exitstudy` | 4 | 0 | 3 | `bundle.py` |

## Earlier archived variants

These 42 groups preserve pre-cleanup code and notes from the original source archive. Some are alternate versions of the same study.

| Directory | Code | Notes | Tables | Starting point |
|---|---:|---:|---:|---|
| `account-shifts-and-stop-recovery` | 22 | 1 | 0 | Do moves against both exchanges' account counts continue? |
| `basket-hedges-and-latency` | 32 | 1 | 0 | Is the previous signal about the coin, the whole market, or both? |
| `candle-sequence.verifying` | 24 | 1 | 0 | Does the sign itself contribute? |
| `delayed-candle` | 33 | 1 | 0 | Forecast the remaining candle after a delayed entry |
| `delivery-curves-exits-and-loss-limits` | 44 | 0 | 0 | `engine.py` |
| `directional-changes` | 28 | 1 | 0 | Directional changes on a common price path |
| `fiat-flow-and-stablecoin-study` | 33 | 0 | 0 | `engine.py` |
| `first-touch` | 36 | 1 | 0 | Does the first price level reached predict a profitable trade? |
| `forecast-attribution` | 34 | 1 | 0 | What did the 12-hour forecast actually capture? |
| `forecast-warnings` | 32 | 1 | 0 | Can the model help an existing profitable schedule avoid losses? |
| `funding-protection-study` | 30 | 1 | 0 | Funding and drawdown test protocol |
| `inventory-capacity` | 35 | 1 | 0 | Can the strategy build and carry the required positions? |
| `inverse-markets-and-joint-feasibility` | 45 | 0 | 0 | `engine.py` |
| `joint-allocation` | 26 | 1 | 0 | Can an hourly portfolio of the six coins generate enough independent returns? |
| `korean-markets-and-capacity` | 33 | 1 | 0 | Can independent won exchanges distinguish local noise from a move in the perpetuals? |
| `krw-turnover-and-positioning` | 22 | 1 | 0 | Where did turnover migrate? |
| `loss-avoidance-research` | 10 | 1 | 0 | Loss avoidance follow-up |
| `loss-first-research` | 18 | 1 | 0 | Loss-first follow-up, frozen before scoring |
| `monthly-entry-study` | 10 | 3 | 0 | Monthly doubling, a new search |
| `network-activity-study` | 38 | 1 | 0 | Information available before a trade |
| `one-candle` | 28 | 1 | 0 | Predict exactly one candle |
| `one-candle-macd` | 36 | 3 | 0 | Adaptive extension after inspecting the lookup results |
| `open-interest-and-loss-forecasts` | 32 | 2 | 0 | Can a common contraction in open futures positions reveal the next move? |
| `options-volatility-study` | 18 | 2 | 0 | Conditioning the high-volume positioning signal on the options market |
| `positioning-exit-study` | 7 | 1 | 0 | Profit protection study |
| `positioning-research` | 30 | 0 | 0 | `verify_results.py` |
| `post-entry-decisions` | 39 | 1 | 0 | New information after entry |
| `premium-pressure-rotation` | 14 | 3 | 0 | Forecasting from the perpetual premium and underlying index |
| `pressure-signals` | 32 | 1 | 0 | First pressure study. Fixed design before forward returns |
| `regime-study` | 23 | 1 | 0 | Regime experiment specification |
| `relative-position-study` | 4 | 1 | 0 | Relative position size |
| `retest-size-capacity` | 46 | 1 | 0 | Failed retests under unusually heavy trading |
| `sequential-policy` | 24 | 1 | 0 | Does trading less frequently let a forecast survive fees? |
| `session-and-path-study` | 21 | 2 | 0 | Can the price path choose the day, direction and contract? |
| `shock-forecast` | 34 | 1 | 0 | Does a shock in one perpetual predict the next candle in a different one? |
| `size-direction` | 28 | 1 | 0 | Size and direction of the next candle |
| `spot-participation-and-hedging` | 21 | 2 | 0 | External factor and beta hedge |
| `staged-orders-capacity` | 41 | 1 | 0 | Multi-fill capacity and causal portfolio tests |
| `standing-limit-orders` | 11 | 1 | 0 | Standing orders into fast price moves |
| `strategy-search-10656` | 17 | 0 | 0 | `acquire.py` |
| `turnover-timing` | 33 | 1 | 0 | Relative trading activity, reversal and attainable returns |
| `usd-spot-funding-study` | 13 | 2 | 0 | Directional movement around the eight-hour funding boundary |
