# How much drawdown does the October overlap require?

**A retrospective upper bound, with no reinforcement learning (RL), neural network (NN) or forecast.** The question is whether both required doublings could occur while avoiding a loss, even if every trade were chosen after seeing the data. The earlier [single-block study](../swing-signal-capacity/drawdown.md) considered the first doubling alone.

With 5 bp per fill, at least one of the six declines below must exceed **5.10%** for any passing account under the model. At 10 bp the corresponding necessary decline exceeds **5.60%**. These statements use minute closes and need no assumption about the signal or leverage. The account must trade only the six USDT perpetuals BTC, ETH, SOL, XRP, BNB and DOGE, use at most 25% of each side's recorded volume at its minute average price, respect the archived maximum order quantity per side per minute and stay within the [open interest allowances](../swing-side-prints/capacity.md). The calculation includes signed funding. It permits inherited positions, both directions at once, fractional fills, hindsight, no impact, no liquidation and free timing. Different capital, prices or participation require new calculations.

| From KST, 2024 | To KST, 2024 |
|---|---|
| Sep 23 12:28 | Sep 24 11:13 |
| Oct 1 08:43 | Oct 1 15:59 |
| Oct 2 02:23 | Oct 2 03:34 |
| Oct 7 10:10 | Oct 11 03:22 |
| Oct 15 23:01 | Oct 16 00:08 |
| Oct 25 06:24 | Oct 26 08:24 |

Let E be equity at Sep 22 09:00. A 1,000 USDT account after 21 required 30-day doublings needs E ≥ 2,097,152,000 USDT. Let G(t) be subsequent net marked gains. Define B at Oct 1 midnight, C at Oct 22 09:00 and D at Nov 1 midnight. These give two requirements, G(C) ≥ E and G(D) − 2 G(B) ≥ E. Avoiding a decline larger than d from i to j requires G(j) − (1−d)G(i) + d E ≥ 0. Replace the last E with G(C), a relaxation.

Combine the two requirements with weights 1−γ and γ. Add any nonnegative multiple of each relaxed decline inequality to the left side. This linear combination of gains must reach E. For each unit of inventory the future weighted marks and the weights on future cash give a transformed sale and purchase price. Cumulative future cash weights are nonnegative for γ between 0 and 0.5. The solver can use the same funding-adjusted, trader-favorable price rounding on the original tape. The [numerical search](search_loss.py) proposes multipliers with [tagged inventory paths](pricing.cpp). The [integer verification](dip.py) recomputes maximum gains with a separate matching and price-bound solver. [Small tests](checks.py) compare against 2,000 enumerated inventory problems, check the weighted gain identity and check the tables.

| Commission | Allowed decline | Upper bound on initial USDT | What follows |
|---|---:|---:|---|
| 5 bp | 5.10% | 998.68 | Fails at 1,000 |
| 5 bp | 5.15% | 1,000.19 | Unresolved |
| 10 bp | 5.60% | 999.14 | Fails at 1,000 |
| 10 bp | 5.65% | 1,001.40 | Unresolved |

[Plan](plan.md) · [All bounds](results.csv) · [5 bp weights](fee-5.json) · [10 bp weights](fee-10.json)

The columns labeled bp in these files store drawdown in basis points. 10000 labels the comparison without a drawdown term. The trial multipliers use a denominator of one billion. Search stopped early on several rejections, so looser certificates for stricter caps can occur. A ceiling above 1,000 gives no example of a feasible account. These losses are necessary in the stated historical model and cannot predict any future loss.

Use `bash run.sh verify` to recheck the arithmetic and small cases. Use `bash run.sh reproduce` from the original research directory to reconstruct all 27 bounds from raw historical records. This requires the archived minute, funding and open interest sources. The numerical search is unnecessary for verification.
