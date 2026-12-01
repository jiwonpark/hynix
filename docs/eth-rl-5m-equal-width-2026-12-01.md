# ETH 5-minute policy, equal span width, normalized — 2026-12-01 KST

The 15-minute, 1-hour, 4-hour, and daily spans now use the same 19 inputs as
the 5-minute span. The inputs are normalized with the training-set mean and
spread, and those numbers stay frozen. This is not authorization for a live
order.

## Inputs

Each span contributes, from its last closed bar:

- the last 16 returns, multiplied by 100 before normalization
- the size of those 16 returns
- the close versus its 20-bar average
- where the close sits in that bar's high-to-low range

A higher-timeframe bar is included only after it closes. The open position
remains −1, 0, or 1 and is not part of the 19. A repeated signal still holds.
A change still pays 0.5 bp. The checkpoint is the best of 40 passes on the
182 days before 2026-06-01. That best pass lost 45.2% on the selection window.

## Score

| Slice | Policy, after cost | Before the change cost | Always long | Always short | Flat |
| --- | ---: | ---: | ---: | ---: | ---: |
| Before June 2026 | −92.9% | +2,701% | +67.9% | | 0% |
| From June 2026 | −58.2% | +1.0% | −17.6% | +3.9% | 0% |

From June 2026 the policy changed position 17,671 times and held on the other
34,861 bars. It was flat on 20,091 bars. The price path before the change cost
was about flat. The changes took the account to −58.2%.
