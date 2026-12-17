# Persistence and pullbacks in adjacent moving averages

**Fixed technical trading rules. No reinforcement learning (RL) or neural network (NN).** Use the adjacent simple moving averages from the [ETH exploration](../swing-ma-crosses/README.md) across all six perpetuals. This is a separate test of persistence across horizons under a shared 5× cap. The chart examined one ETH interval and minimum lots. The portfolio uses target fractions, different trading feeds and every complete evaluation period, including warmup for the averages. All histories have already informed research, including the choice to examine these averages.

## Signal

At five minutes after every four-hour UTC boundary use only completed candles on BTC, ETH, SOL, XRP, BNB and DOGE USDT perpetuals. For each of 5m, 15m, 1h, 4h and 1D use seven adjacent pairs from MA2/4 to MA128/256. Each pair votes long if the shorter average is above, short if below. Preserve the last strict side while equal. A change of side is a cross. The first decision uses existing sides from earlier candles. Archive the counts of all crosses even between decisions.

For an adjacent pair n and 2n the difference has the sign of the change in mean price between two successive groups of n closes. Group votes by the elapsed time of one such group. For example MA8/16 at 15m and MA2/4 at 1h measure changes over the same two-hour span. Take their average before combining horizons. Of 25 distinct elapsed spans, 13 are shorter than one day and 12 are at least one day. Let F and S be the averages in these two groups. Include all pairs and intervals at equal weight within each span.

Use the following eight target signals. The state from a prior signal can influence the next. No signal may read the position, size rounding or account. A zero target requests complete reduction. Every four-hour decision emits a new desired signal, even when the direction persists.

- **Pullback, primary.** Establish a long preference with S at least +0.5 and F negative. Mirror for a short. Keep the preference until S becomes neutral or goes against it. Diminishing S scales out, recovering S scales in. A new qualifying opposite preference can replace the old one. Magnitude is the absolute value of S.
- **Rebound.** Same primary rule but wait for F to move from nonpositive to positive in a positive slow trend, or nonnegative to negative in a negative slow trend.
- **Alignment.** Require F in the slow direction to establish the preference without requiring a crossing.
- **Slow only.** Establish the preference when the absolute value of S is at least 0.5 regardless of F.
- **Continuous.** Use S directly, including weak values, without a persistence gate.
- **All spans.** The 25 span averages have equal weight in a single continuous score.
- **All pairs.** Equal weight across the 35 pair/interval votes, including overlapping elapsed spans.
- **Daily.** Average the seven daily pair votes directly.

## Sizing and tests

Map each signed score to 2× that fraction of equity. Scale all proportionally if gross would exceed 4×. The remaining margin below the 5× entry cap is intentional given the adverse price findings in the previous experiment. Compare a lower-risk primary using half of every target. Use the existing order engine for minimums, one-minute lag, 5 bp each side, 25% participation at side prices, signed historical funding, order maximums, exposure trims and intraminute stress. Repeat at 5 minutes and 10 bp independently and together, and an additional 5 bp price impact. Keep rejected histories visible. Require all 43 KST calendar months and all 46 anchored blocks to pass, separately. Audit the first half with future prices removed, reconcile all active entry signs and compare account histories independently at base and combined costs. Apply the necessary block capacity screen separately from any forecasting work. No results are used to tune these rules.
