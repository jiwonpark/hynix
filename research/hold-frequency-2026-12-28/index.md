# Six-coin Hold tests by strategy

All 33 additions are fixed rules on supervised boosted trees and neural network sizing with weekly ridge forecasts. No RL. [Entry, exit, funding and training details](README.md) · [All 43 months](all-months.csv) · [Every scenario](tested.csv) · [Isolated extras](isolated.csv)

Entries are new openings. Win rate excludes open trades. Returns and drawdowns use three fresh portfolios. Tests count improvements on all four criteria versus original Hold in three histories under five execution assumptions.

| Replay | Openings/day | Win | Net 700d | Net 335d | Net 360d | Worst DD | Tests | Dec 18d paper net |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Hold · All idle hours](http://127.0.0.1:60192/archive?s=182&e=0&w=2&c=1&risk=dd&year=2026#chart) | 0.976 | 51.84% | +1,965.70% | +348.81% | +463.45% | -31.39% | 0/15 | -1.160% |
| [Price vote · 99%](http://127.0.0.1:60192/archive?s=256&e=0&w=2&c=1&risk=dd&year=2026#chart) | 0.991 | 50.73% | +2,026.48% | +384.40% | +468.08% | -30.64% | 5/15 | -1.144% |
| [Confirmed turns · shared](http://127.0.0.1:60192/archive?s=257&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.287 | 55.67% | +2,021.84% | +394.78% | +482.46% | -30.53% | 15/15 | -1.505% |
| [Quiet + pullback · 12h](http://127.0.0.1:60192/archive?s=258&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.783 | 57.83% | +2,012.73% | +381.48% | +468.55% | -30.63% | 11/15 | -1.301% |
| [Two reversals · 48h](http://127.0.0.1:60192/archive?s=259&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.713 | 60.39% | +1,976.89% | +383.06% | +470.22% | -30.67% | 10/15 | -1.109% |
| [Confirmed turns · capped](http://127.0.0.1:60192/archive?s=260&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.277 | 55.68% | +2,012.74% | +390.74% | +472.29% | -30.71% | 15/15 | -1.435% |
| [Quiet reversal · 5% size](http://127.0.0.1:60192/archive?s=261&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.441 | 57.03% | +2,018.93% | +377.13% | +468.47% | -30.69% | 11/15 | -1.009% |
| [Quiet + pullback · one signal](http://127.0.0.1:60192/archive?s=262&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.251 | 55.66% | +2,040.14% | +377.67% | +467.40% | -30.41% | 13/15 | -1.040% |
| [Quiet + pullback · mixed market](http://127.0.0.1:60192/archive?s=263&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.202 | 54.33% | +2,019.25% | +386.54% | +468.28% | -30.54% | 12/15 | -1.093% |
| [Volume reversal · 1% target](http://127.0.0.1:60192/archive?s=264&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.290 | 55.01% | +2,005.22% | +393.69% | +466.43% | -30.57% | 12/15 | -1.194% |
| [Volume reversal · 5% size](http://127.0.0.1:60192/archive?s=265&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.294 | 55.80% | +1,992.40% | +390.40% | +468.15% | -30.63% | 10/15 | -1.243% |
| [Volume reversal · shared](http://127.0.0.1:60192/archive?s=266&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.305 | 55.95% | +1,987.73% | +396.91% | +466.38% | -30.69% | 9/15 | -1.270% |
| [Volume reversal · weekly](http://127.0.0.1:60192/archive?s=267&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.100 | 53.07% | +2,027.59% | +393.17% | +468.58% | -30.39% | 11/15 | -1.342% |
| [Three setups · daily](http://127.0.0.1:60192/archive?s=268&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.430 | 56.91% | +2,003.02% | +392.45% | +470.74% | -30.67% | 10/15 | -1.316% |
| [Three setups · 4h](http://127.0.0.1:60192/archive?s=269&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.322 | 55.87% | +1,997.78% | +386.81% | +468.30% | -30.82% | 12/15 | -1.310% |
| [Three setups · breadth](http://127.0.0.1:60192/archive?s=270&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.267 | 55.56% | +1,999.19% | +391.44% | +477.07% | -30.58% | 13/15 | -1.192% |
| [Three setups · 15m turn](http://127.0.0.1:60192/archive?s=271&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.328 | 55.63% | +1,985.49% | +385.65% | +471.22% | -30.71% | 12/15 | -1.471% |
| [Lagging coin · shared](http://127.0.0.1:60192/archive?s=272&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.105 | 52.77% | +2,078.47% | +379.94% | +470.34% | -30.39% | 12/15 | -1.263% |
| [Basket pullback · daily](http://127.0.0.1:60192/archive?s=273&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.301 | 55.99% | +2,021.44% | +390.17% | +466.37% | -30.51% | 9/15 | -1.532% |
| [Basket pullback · taker flow](http://127.0.0.1:60192/archive?s=274&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.114 | 52.71% | +1,998.70% | +384.83% | +467.24% | -30.56% | 8/15 | -1.158% |
| [Basket pullback · 5% size](http://127.0.0.1:60192/archive?s=275&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.351 | 56.28% | +2,045.59% | +387.34% | +465.04% | -30.69% | 13/15 | -1.337% |
| [Basket pullback · breadth](http://127.0.0.1:60192/archive?s=276&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.064 | 52.43% | +2,028.76% | +384.65% | +474.05% | -31.24% | 8/15 | -1.042% |
| [Basket pullback · 15m turn](http://127.0.0.1:60192/archive?s=277&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.156 | 53.82% | +2,024.62% | +391.60% | +468.41% | -30.76% | 12/15 | -1.613% |
| [Basket pullback · shared](http://127.0.0.1:60192/archive?s=278&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.365 | 55.58% | +2,012.58% | +384.97% | +464.99% | -30.98% | 8/15 | -1.207% |
| [Basket pullback · 4h](http://127.0.0.1:60192/archive?s=279&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.315 | 55.90% | +2,016.53% | +383.87% | +468.59% | -31.22% | 9/15 | -1.532% |
| [Basket pullback · weekly](http://127.0.0.1:60192/archive?s=280&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.226 | 54.63% | +2,030.17% | +385.71% | +466.43% | -30.93% | 10/15 | -1.532% |
| [Two reversals · mixed market](http://127.0.0.1:60192/archive?s=281&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.169 | 53.84% | +2,007.32% | +384.87% | +466.24% | -30.52% | 13/15 | -1.280% |
| [Volume + pullback · mixed market](http://127.0.0.1:60192/archive?s=282&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.285 | 55.79% | +2,014.03% | +392.18% | +468.15% | -30.47% | 13/15 | -1.229% |
| [Volume + pullback · 12h](http://127.0.0.1:60192/archive?s=283&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.571 | 56.99% | +2,002.29% | +392.34% | +467.49% | -30.74% | 10/15 | -1.441% |
| [Volume + pullback · one signal](http://127.0.0.1:60192/archive?s=284&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.153 | 53.77% | +2,017.75% | +386.85% | +470.63% | -30.62% | 13/15 | -1.229% |
| [Three setups · against week](http://127.0.0.1:60192/archive?s=285&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.513 | 57.83% | +1,988.30% | +384.14% | +468.33% | -31.06% | 10/15 | -1.058% |
| [Deep pullback · shared](http://127.0.0.1:60192/archive?s=286&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.151 | 52.84% | +2,007.45% | +385.22% | +467.94% | -30.40% | 7/15 | -1.325% |
| [Trend pullback · 5% size](http://127.0.0.1:60192/archive?s=287&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.233 | 53.79% | +2,009.67% | +384.03% | +464.85% | -30.58% | 10/15 | -1.502% |
| [Quiet reversal · daily](http://127.0.0.1:60192/archive?s=288&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.153 | 53.33% | +1,997.15% | +390.90% | +464.95% | -30.77% | 7/15 | -1.102% |
| [Three setups · mixed market](http://127.0.0.1:60192/archive?s=289&e=0&w=2&c=1&risk=dd&year=2026#chart) | 1.313 | 55.99% | +1,997.90% | +390.40% | +466.74% | -30.59% | 12/15 | -1.229% |

**Confirmed turns · shared** · `retrace_one`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Both need the last 15 minutes to confirm the trade. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. This third rule must agree with the weekly direction. Target 10% of equity per coin divided by that hour’s number of new signals, with a divisor of at least one, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Quiet + pullback · 12h** · `pair_fast`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 12h or on primary takeover.

**Two reversals · 48h** · `fade_slow`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 48h or on primary takeover.

**Confirmed turns · capped** · `retrace_two`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Both need the last 15 minutes to confirm the trade. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. This third rule must agree with the weekly direction. Target 5% of equity per coin and 10% total for these extra requests, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Quiet reversal · 5% size** · `quiet_half`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Quiet + pullback · one signal** · `pair_sparse`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require exactly one coin with a supplemental signal that hour. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Quiet + pullback · mixed market** · `pair_balanced`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Skip when the net hourly direction count of the five other coins exceeds three in magnitude. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Volume reversal · 1% target** · `absorb_100half`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Target 5% of equity per coin, subject to spare capacity. End the extra request at 1% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Volume reversal · 5% size** · `absorb_half`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Volume reversal · shared** · `absorb_shared`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Target 10% of equity per coin divided by that hour’s number of new signals, with a divisor of at least one, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Volume reversal · weekly** · `absorb_week`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Require confirmation from the seven-day return. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Three setups · daily** · `aligned_day`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Require confirmation from the daily return. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Three setups · 4h** · `aligned_four`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Require confirmation from the four-hour return. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Three setups · breadth** · `aligned_peer`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Require confirmation from the net hourly direction of the other coins. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Three setups · 15m turn** · `aligned_rebound`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Require confirmation from the 15-minute return. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Lagging coin · shared** · `broad0_batch`

Follow a net breakout by at least two other coins this hour. Require relative four-hour underperformance in that direction and a one-hour pullback of at least 0.15% in log price. Target 10% of equity per coin divided by that hour’s number of new signals, with a divisor of at least one, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · daily** · `dip_day`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require confirmation from the daily return. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · taker flow** · `dip_flow`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require confirmation from the one-hour taker flow. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · 5% size** · `dip_half`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · breadth** · `dip_peers`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require confirmation from the net hourly direction of the other coins. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · 15m turn** · `dip_rebound`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require confirmation from the 15-minute return. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · shared** · `dip_shared`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Target 10% of equity per coin divided by that hour’s number of new signals, with a divisor of at least one, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · 4h** · `dip_still`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require confirmation from the four-hour return. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Basket pullback · weekly** · `dip_week`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require confirmation from the seven-day return. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Two reversals · mixed market** · `fade_balanced`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Skip when the net hourly direction count of the five other coins exceeds three in magnitude. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Volume + pullback · mixed market** · `liquid_balanced`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Skip when the net hourly direction count of the five other coins exceeds three in magnitude. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Volume + pullback · 12h** · `liquid_fast`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 12h or on primary takeover.

**Volume + pullback · one signal** · `liquid_sparse`

Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require exactly one coin with a supplemental signal that hour. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Three setups · against week** · `opposed_week`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Trade against the weekly direction. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Deep pullback · shared** · `pull2_batch`

Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Require at least 0.60% hourly retracement in log price. Target 10% of equity per coin divided by that hour’s number of new signals, with a divisor of at least one, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Trend pullback · 5% size** · `pullback4_half`

Follow matching daily and weekly directions after a four-hour move against them exceeding three times hourly volatility. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Quiet reversal · daily** · `quiet_day`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Require confirmation from the daily return. Target 10% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.

**Three setups · mixed market** · `three_balanced`

Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal. Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour. Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal. Skip when the net hourly direction count of the five other coins exceeds three in magnitude. Target 5% of equity per coin, subject to spare capacity. End the extra request at 0.6% favorable or 3% adverse from the signal mark on a completed 5m close, after 24h or on primary takeover.
