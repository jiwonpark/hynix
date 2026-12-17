# Do moving-average pullbacks help a six-market portfolio?

**Fixed trading rules with no reinforcement learning (RL) or neural network (NN).** Compare seven adjacent simple moving-average pairs from MA2/4 through MA128/256 on each of five timeframes. A fast average crossing upward votes long until a downward cross changes its vote to short. The strategy can trade BTC, ETH, SOL, XRP, BNB and DOGE USDT perpetuals together.

**No comparison reached the goal.** The primary rule doubled in four of 43 complete calendar months and four of 46 fixed 30-day blocks. It lost money in 29 months and 29 blocks. Its three full-window returns were negative and maximum drawdown reached 97.69%. Waiting for confirmation helped in two histories and hurt in one. Neither approach was safe.

[Plan](plan.md) · [Raw cross counts](counts.csv.gz) · [All native cross events](crosses.csv.gz) · [Entry signals](entry_signals.csv.gz) · [Every month and block](periods.csv.gz) · [Account summaries](summary.csv.gz)

## How the strategy works

* At five minutes after each four-hour UTC boundary, use the last completed 5m, 15m, 1h, 4h and daily closes. Each pair keeps its last strict side through ties. The original [ETH chart](../swing-ma-crosses/README.md) and this portfolio use the same adjacent crossing definition. The portfolio uses persistent votes and the perpetual feed for all six instruments. The 1,939,636 native events include 969,879 upward crosses and 969,757 downward crosses. Several events can occur between portfolio decisions.
* Each pair compares two consecutive windows of the shorter length. Eight 15m candles and two hourly candles both span two hours. Average votes with matching elapsed spans first. The 35 pairs per market give 25 distinct spans. The 13 spans below a day form the fast score and the 12 longer spans form the slow score.
* A slow score at least +0.5 and negative fast score establishes a long preference on a pullback. A slow score at most −0.5 and positive fast score establishes a short preference. Keep that preference until the slow score becomes neutral or changes sign. Increase or reduce the target as the absolute slow score strengthens or weakens. The rebound variant waits for the fast score to cross back in the direction of the strong slow score. The alignment variant requires only that it already point that way. The slow-only variant ignores the fast score. Continuous uses the slow score directly. The final comparisons average all spans, all pairs or just the seven daily pairs.
* Target twice the signed score in units of equity with proportional scaling down to 4× aggregate gross, allowing room for the shared 5× entry limit. The smaller primary variant halves those targets. The replay starts each window with 1,000 USDT. Orders can start one minute later and work toward the current target at up to 25% of printed volume per side at that side's average price. Apply contract and quantity constraints, a shared exposure check, signed historical funding and 5 bp commission per side. Mark remaining positions at the end. All windows were used previously in research.

## Net returns and worst drawdown in percent

| Rule | Older 700 days | Middle 335 days | Recent 360 days | Worst drawdown | Months doubled | Blocks doubled |
|---|---:|---:|---:|---:|---:|---:|
| Pullback | −80.42 | −87.03 | −59.92 | −97.69 | 4 | 4 |
| Rebound | −73.19 | −88.79 | −52.62 | −97.98 | 4 | 4 |
| Alignment | −82.18 | −87.73 | −48.32 | −97.43 | 5 | 4 |
| Slow only | −84.13 | −87.68 | −50.37 | −97.78 | 5 | 4 |
| Continuous | −76.67 | −88.04 | −51.27 | −97.14 | 4 | 4 |
| All 25 spans | −99.33 | −93.09 | −82.10 | −99.74 | 0 | 1 |
| All 35 pairs | −97.16 | −93.56 | −82.74 | −99.69 | 2 | 2 |
| Daily pairs | −80.54 | −92.74 | −44.92 | −98.02 | 3 | 4 |
| Half-size pullback | +17.77 | −33.52 | −1.27 | −80.71 | 1 | 0 |

| Pullback under stress | Older | Middle | Recent | Worst drawdown |
|---|---:|---:|---:|---:|
| Five-minute delay | −80.27 | −87.29 | −61.83 | −97.66 |
| Double commission | −88.41 | −93.42 | −68.11 | −98.30 |
| Both changes | −87.75 | −93.61 | −70.87 | −98.20 |
| Extra 5 bp adverse fill | −87.83 | −93.61 | −68.12 | −98.26 |

## Where the losses came from

A closed position episode starts with a fill from zero and ends when that instrument returns to zero. It can include many additions and reductions. Open episodes at the final mark contribute to account equity. Only closed episodes enter the win rates.

| Rule | Closed episodes | Profitable | Win rate |
|---|---:|---:|---:|
| Pullback | 495 | 115 | 23.23% |
| Rebound | 438 | 102 | 23.29% |
| Half-size pullback | 489 | 120 | 24.54% |
| Daily pairs | 931 | 257 | 27.60% |

[Episode ledger](episodes.csv.gz) · [Long and short breakdown](closed.csv.gz) · [KST daily contributions](daily.csv.gz) · [Account cash flows](accounts.csv.gz)

Short trades lost heavily. The older account had 15 profitable shorts out of 117 and lost 1,056.22 USDT on closed shorts. Closed longs gained 82.43 USDT. The middle and recent accounts lost on both sides. The primary rule lost on price changes in every window even before trading costs. Sizing changed the entire equity path. At half size the older account earned 573.09 USDT from prices and paid 395.40 in fees and funding, and still experienced an 80.71% drawdown.

The largest daily percentage loss on the primary rule was 46.99% on October 11, 2025 KST. BNB alone lost about 97 USDT of the account's 197 USDT decline. On March 3, 2025 all six markets lost money for a 37.7% decline. The portfolio sometimes carried the same directional risk across many assets. A profitable stretch could also be unusually large, including +450.69% in November 2024. Those gains did not persist across months.

## Would another allocation solve it?

A separate [hindsight calculation](bounds.csv.gz) allowed independent switches among all nine directions per market at every minute, perfect sizing with unlimited leverage and inherited positions under the historical [inventory allowances](../swing-side-prints/capacity.md). Unsupported positions must be reduced toward zero at the permitted rate. Even this relaxation of the rules could support at most 923.43 USDT of original equity, rounded up, for the target in the 22nd block of the oldest window. The actual initial balance was 1,000. This rules out sizing changes or switching among the same signals with this execution rule. Letting every market trade in either direction removes the exclusion. Changing the trading clock, signs, obligation to reduce or access to liquidity is outside this bound.

## Checks

The [signal code](span_votes.py) computes averages from integer closing prices with direct sum checks. It reconciles every overlapping perpetual cross in the 700-day ETH chart, verifies all daily price digests and recomputes truncated histories. [Checks](check_cross.py) reconstruct sampled sides from the full crossing sequences and check the persistent signal against independent runs of the slow sign. [Order accounting](audit.csv.gz) independently reconstructed 36,158,400 minute observations and 386,235 fills in the 54 base and combined stress accounts. None of the 135 histories breached the entry check. The highest conservative entry bound was 4.853×, rounded up. All 4,005 monthly and block returns were checked separately, including periods crossing existing positions.

Run `bash run.sh verify` for saved evidence or `bash run.sh reproduce` to regenerate all tests from the local archive. No order placement or online access is used.
