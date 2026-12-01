# Tab 13 Lighter ETH spread skim — 2026-12-01 KST

The Lighter Spread tab replays this rule on public Lighter ETH perpetual
prints, market 0. It is not authorization for live orders. The market schedule
read with the tape was 0 maker fee and 0 taker fee.

## Exact causal rule

The age limit, 3 bp quiet-book cap, 1 second entry rest, 3 second scratch, and
300 ms taker delay were written down before this tape was scored. Nothing in
the tape was used to change them.

A sell print emits a long signal when the latest buy print is at most 1 second
old and the implied spread is positive and at most 3 bp. A buy print emits the
short signal on the same terms. The paper order joins that fresh price. It
fills only when a later print trades through the price. The fill price is the
quote, not the later print. The maker target is the other touch from the
signal, with the same through-price rule. If the target has not filled by the
scratch time plus 300 ms, the next print is the scratch and its price is the
exit. One fill is open at a time. Later signals are still recorded.

## Tape

The request was the latest six hours. The public trade cursor returned 9,974
prints, from 2026-12-01 11:56:05 KST to 2026-12-01 12:37:29 KST, about 0.69
hours, and then ended.

## Score

5,795 signals, 368 fills, mean −0.90 bp, return −3.25%, max drawdown 3.27%,
win rate 54.1%. Targets 159, scratches 209. Neither hour in the tape had a
positive average fill. The gross and the net are the same because the public
market fee is zero.

The median spread on the signals is 0.53 bp. One hundred perfect captures of
that spread every day for 30 days, kept at 5x with no losses, compounds to
about +121%. That figure is the ceiling panel. It is not the replay. The
replay’s average fill is −0.90 bp.
