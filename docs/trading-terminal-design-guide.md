# Trading terminal condition status

Every user-facing entry or exit condition in every trading tab and strategy must show its **own evaluated state** next to that condition. An overall strategy badge or `ON/OFF` switch cannot substitute for a per-condition verdict. Use the same visual language throughout the terminal: `PASS` when the evaluated predicate is true, `WAITING` when it is false, `OFF` when an optional rule is disabled, and `UNAVAILABLE` or `N/A` when the required completed candle or position does not exist. Never render a default `PASS` for missing data.

The status must come from the same predicate and parameters that the live engine or replay uses. Show the measured value and threshold in the badge tooltip or alongside the row, and identify the source (`LIVE` or `PAPER`) and evaluated candle time. Recompute or clear the verdict when the symbol, interval, strategy, parameter, switch, or replay result changes. Do not leave a prior result visible while a new replay is running or has failed. A live-only execution check that replay cannot model must say so and remain separate from strategy conditions.

The OU mean-reversion panel in Tab 3 and the strategy panels in Tab 4 and Tab 5 follow this rule. OU entry Z, half-life, minimum deviation, macro EMA alignment, and stop-zone checks each need a verdict; neutral-Z exit and the always-active emergency stop need separate verdicts. Grid, Trend MA Stack, Multi-Factor Gate, Macro Trend Reversion, and Custom Rule Composer likewise need a verdict for every actual entry and exit predicate evaluated by their causal engine. Exit predicates that require an open position display `N/A` when none exists.

All testable strategies presented across the terminal are deployable to autonomous live execution, never restricted to Grid. Strategy parameters (entry/exit thresholds, lookback windows, quorum counts, and pullback distances) are fully wired and persisted on the live executor. When a strategy is deployed, the live daemon evaluates that strategy's real rules on incoming completed candles and verifies the current executable order book quote prior to order entry. Per-condition verdicts reflect the active mode, labeled `LIVE` when evaluating completed candles and inventory on the running executor, and `PAPER` during replay simulation.

Each visible optional condition (such as Base Entry Spacing, Dwell Anti-Churn, Peak-Out Rollover, Trend MA Stacking, and Convergence Target) must remain independently switchable and persistable to the live bot when deployed, with its applicable threshold adjustable and wired to the actual engine. Never present a decorative switch or ignore condition toggles during live strategy deployment. Show execution safeguards such as order validity, reconciliation, and account limits in a separate group, without decorative switches. Verify at least one mixed case where one condition passes and another waits, a disabled condition, missing/stale data, and a parameter change that flips the replay verdict.

For single-leg Tab 5, distinguish **exposure** from **margin**. Exchange leverage or the 10× assumption used to estimate initial margin does not make a 10× account position an acceptable risk target. A single-leg position has no hedge: its approximate loss from an adverse price move is `account-wide gross notional × move percentage`, regardless of how little initial margin the exchange requires. Limit projected account-wide gross exposure to `account collateral × (10% equity-loss budget ÷ 10% adverse-move scenario)`, currently a 1× gross cap. Recompute the dollar cap and remaining entry capacity from fresh collateral and all account positions; other Lighter positions consume the same budget. For example, $170 collateral with $20 existing gross exposure leaves about $150 for the next entry before rounding.

Tab 5's live entry-rate control is an execution slicer, not a strategy-signal frequency control. One qualifying completed-candle entry signal starts a persistent campaign: `notional_usd` is the size of every child order, `max_tranches` is the total bot-owned piece cap, and `min_seconds_between_orders` sets the target pacing between pieces. The campaign must stop on an exit or opposite signal, bot pause, reconciliation, emergency flatten, configured tranche limit, or a fresh account-safety/capacity rejection. Each child fill is execution history associated with the original signal; it must not create additional `entry_signals`. Label this behavior as live-only because replay continues to model the strategy signal and target fill independently of real order timing.

Check available margin separately. As in Tab 2, apply the 25% buffer to estimated **initial margin**, not to full order notional: `required margin = max($2.50, next order notional ÷ 10 × 1.25)`. A $150 order therefore needs an estimated $18.75 of available margin, while the exposure check still requires projected account-wide gross notional to stay within the 1× cap. The 10× value is a conservative margin-estimation assumption, not a target leverage or permission to exceed the exposure cap. These are execution/account safeguards, shown separately from optional strategy conditions and without fake switches.

Show projected next-entry account-wide gross leverage, the buffered margin requirement, and estimated account-equity loss under the 10% adverse-move scenario. Label the scenario as an estimate, not a worst-case loss or liquidation threshold; gaps, fees, and liquidation can produce different outcomes. The UI preview may use the requested order notional, but the final server-side checks must use the rounded executable quantity, current quote, fresh collateral, and fresh account positions before ordering.

## Lighter order-flow research exception

The Lighter Order-Flow Lab is a prospective market-data and paper-replay surface,
not an autonomous live strategy. It has no order-submission endpoint. The tab and
navigation badge must say `SHADOW ONLY`; its live-market condition column means a
shadow evaluation of current WebSocket data, not permission to trade. Authenticated
configuration edits change the same causal evaluator used by subsequent shadow
decisions and explicit in-memory replay, but the live-enable control remains locked.
This is an intentional exception to the deployable-strategy rule above until an
audited executor, durable raw L2 replay, native protection, and the validation gates
below exist. Do not call it deployed, armed, or live trading before then.

Use a dedicated read-only `order_book/{market}` plus `trade/{market}` WebSocket.
Validate every `begin_nonce` against the prior `nonce`; reconnect from a full
snapshot and mark the intervening period unavailable after a gap. Strategy inputs
are top-N depth imbalance, microprice displacement, public aggressive trade flow,
short-horizon price momentum, maximum spread, and expected edge after explicit
round-trip costs. Each optional predicate and threshold remains independently
editable and returns PAPER and live-market-shadow PASS/WAITING/OFF/UNAVAILABLE with
source and KST time. Quote freshness, sequence validity, IOC price bounds,
reconciliation, account exposure, and recovery are non-optional execution
safeguards and never suppress or fabricate `entry_signals`.

Evaluate every accepted decision snapshot without position, capacity, balance,
margin, or recovery state and retain every match in `entry_signals`. Paper
positions may independently suppress simulated fills and drive exits, fees, and
P&L. Replay is prospective and in-memory until durable raw depth recording is
implemented; state this limitation and never imply that candle history reconstructs
past L2. A configuration change or explicit rerun must causally reevaluate retained
snapshots with the current settings instead of returning signals calculated under
an older configuration.

The Order-Flow Lab collector owns one public BTC socket on a dedicated event
loop. It targets a 500 ms sample interval and uses only trades received by the
book timestamp. The first valid book 5–10 seconds later resolves each forecast.
With no book in that window, the next observation counts a miss and skips the
weight update. Coverage divides scored forecasts by scored plus missed forecasts.
Show the latest five minutes of resolutions since collector startup separately
from persisted totals. A gap in observations makes the forecast stale even when
the last measured coverage was high. The paper model's overlapping action scores
are distinct from the simulated account in the strategy replay. The dashboard
requests a compact replay with every signal, fill and trade and just the latest
condition evaluation. The default API retains all evaluations.

The Order-Flow Lab compares Adaptive, Frozen at launch (the original starting
weights), Sequence MLP, CNN + GRU + TCN and the Uniform control. Each starts
with $10,000 in an independent paper wallet on its first executable book
with a forecast. Preserve prior balances, trades, learned weights, original
frozen weights and pending calls. No historical signals create fills.
The five-second forecast comparison begins at hybrid enrollment and scores only books
with all five forecasts. The earlier four-model scores continue under
`mlp_matched`. The sixth wallet is a second execution policy for the same
network. Keep its results out of five-second prediction statistics. Track
signals, entries, closes, wins and equity change separately in `wallet_matched`
from the first executable multi-horizon forecast. Include wallet activity
while another model is warming up. The "Both hybrid wallets" filter compares
two portfolios but displays their shared forecast accuracy only once.
Display lifetime balances and per-model start times separately. Balanced
direction accuracy averages up and down recall once both have occurred.

The Lighter equity chart and its table use one period selector, one model
filter and the same book timestamp. Highlight the table column plotted.
Matched period defaults to the latest shared wallet start. Plot each
wallet's change from its own equity at that instant, with a zero reference.
Lifetime plots actual USD equity from each launch with a $10,000 reference
and reports net P&L from that balance. Remember the choice locally. The
separate wallet cards always show lifetime totals. Both views include open
P&L. Break the line and show Delayed when the current mark is unavailable.

Keep the latest 180 recorded points and up to 360 older equity samples in the
checkpoint. Preserve enrollment points and break lines across missing history.
Label compressed gaps over five minutes. On migration, an optional
`lighter_paper_equity_history.json` can supply older marks for the same
session only. It cannot change forecasts, fills, wallets or weights.

The hybrid CNN consumes adjacent levels from ten bids and asks. The GRU
reads the latest eight individual prints available per snapshot, oldest first.
Its state starts at zero for each trailing tape. The causal TCN combines
eight successive book and trade encodings with dilations 1, 2 and 4.
The model inspector shows the pooled CNN outputs, GRU state and final TCN
activations captured when the forecast was issued. The weight and contribution
controls apply to the linear and MLP diagrams. The hybrid's four forecasts
show probabilities, absolute move size and realized volatility in basis points.
Volatility is the square root of the sum of squared book-to-book returns.

Each 5, 15, 30 and 60 second head learns move probability and conditional
direction along with size and volatility. The original hybrid uses five-second
probabilities and class-average returns. Hybrid · multi uses the same four
outputs without any additional training. For each horizon, estimate the signed
move as `size × (up − down) / (up + down)`. Size is trained on all returns,
so use the conditional directional bias. Zero directional mass or tied
directions give no signal. Estimate net edge as the absolute signed move
less the current full spread, in basis points. This is a forecast heuristic,
not a guaranteed return.

Among heads with a winning directional class and sufficient confidence,
select the largest net edge, preferring a shorter hold on ties. Apply the
shared expected-edge rule to the winner. Both hybrid wallets use the same
configurable confidence floor (initially 0.45) and the authenticated minimum
net edge setting. The confidence setting applies only to forward hybrid
wallets. The strategy replay cannot simulate either hybrid policy. Show
forecast-time estimates and condition verdicts in the model inspector.
Record signals even when the wallet is occupied or depth is insufficient.
Fix the due time and forecast edge at the fill. A new estimate cannot change
an open trade's exit time. Both policies consume the same five levels of
execution depth. A gap over five seconds invalidates
incomplete training paths and restarts the eight-book context. Pending
five-second paper calls still follow the common scoring and exit windows.
Online updates train all encoders on newly observed outcomes and persist with
the paper wallets. The hybrid learning panel reports these continuous-path
labels independently of matched wallet scores.

Run `python -m scripts.pretrain_lighter_hybrid TAPE.jsonl.gz SEED.json`
to train a fresh seed. Training uses the first 80% of the chronological tape,
rejects targets crossing the split and reserves the later segment for a frozen
test. The original archive has five levels on each side. Missing depth is
masked and each print can appear in several trailing snapshots. The seed
contains weights and evaluation metadata only. A saved online checkpoint
takes precedence on restart. The existing six-feature walk-forward replay
does not test the hybrid. Its test results appear in the hybrid learning panel.

Score the original forecast on every resolved book, even while occupied.
Up vs down compares the two probabilities on actual non-flat moves, including
skipped entries. An exact tie earns half credit. The three-class score breaks
ties down. Show rolling 100-label accuracy and wait for two complete windows
before reporting a change. The uniform control never signals. In the
prediction history, actual returns and correctness marks refer to five
seconds. The multi column displays the decision, horizon and estimated edge.

The BTC hit and miss histograms group realized five-second moves in basis
points. The flat bin includes both ±0.2 bps boundaries. The other cutoffs
are ±0.5, ±1, ±2 and ±4 bps. Values exactly on an edge go in the bin closer
to zero. The two outer bars include moves beyond ±4 bps. The API supplies
the ranges for all models. The charts share a count scale. When the ranges
change, rebuild the counters from retained, resolved forecasts and report
their actual coverage separately from all-time and matched score counts.

The wallets account for the classifier's existing action stream. Each wallet
reserves up to $100 for one position, enters at displayed top size, marks to
opposite-side depth, and closes at the first executable book at or after the
forecast horizon. Crossing the spread is included, exchange fees are zero and
there is no latency or queue simulation. Delayed exits use observed depth even
after a forecast expires. An entry rejected by the edge filter still permits
marks and due exits. A book accepted solely for learning cannot fill or mark
a wallet. The learner checkpoint includes unresolved forecasts, wallet
balances, positions, counters, 60 recent results, 30 closed trades per model and
180 sampled curve points. Public market prints come from the current validated
connection. Pausing the displayed history leaves collection and learning active.

Inside the models uses a shared book timestamp. The MLP panel shows the
original 16 × 6 scaled inputs, the activations of 24 ReLU units and the
signed output weights or contributions, scaled to the strongest displayed
connection in that layer. Only the strongest of 96 inputs per hidden unit
is drawn, selected by absolute weight or absolute contribution. Pausing pins
the recorded network view and wallet decision. The linear diagrams show the original six scaled features and
the same three output classes. Line width represents the absolute weight or
its absolute contribution to the class score on a shared scale. Positive
links are solid and negative links are dashed. The read-only model-stream
endpoint sends up to 60 recent forecasts on connection, then new calls and
resolutions. The tab keeps up to 1,000 received frames. Historical inputs
and weights are captured at issue time. Earlier records without weights
remain in prediction history without an inspection link.

Pausing the model view pins its timeline while new books arrive. A pending
call can resolve in place. History timestamps and the last scored result
open the corresponding forecast. Go live returns to the latest received book.
Closing the tab stops streaming. If delivery stalls, the status poll supplies
the latest full frame and the panel labels delayed data using the book clock.
The graph controls have no effect on predictions or execution.

The Order-Flow Lab candle caption follows the latest candle open, not the
response cache. Label the chart `STALE` when that open is missing or older than
three selected intervals. The shared candle route sets `stale` while a refresh
is already in flight; that flag alone must not produce `BTC candle data is
stale` or withhold chart readiness. A failed candle read still shows its error.

Live execution remains locked while any legacy Lighter recovery issue exists and
until there are at least 30 days and 1,000 causal signals spanning multiple regimes
with positive out-of-sample results under doubled latency and costs. The first pilot
starts around 1× gross exposure with a 2× hard cap; high leverage is not a starting
default or a validation shortcut.
# Paper/backtest entry signals

Paper and backtest charts have two separate event streams:

- `entry_signals`: every completed candle where all enabled entry conditions pass.
  This stream is evaluated as flat and is independent of positions, tranches,
  account capacity, balances, margin, recovery, and order state.
- simulated fills/trades: the position-aware accounting stream used for exits,
  P&L, fees, and open-position summaries.

Render entry arrows from `entry_signals`, never by inferring them from trades or
open positions. Label counts separately (for example, “12 entry signals · 3
simulated fills”). A strategy may use prior signal history for an enabled spacing
or cooldown rule; it may not use open-position history to suppress a marker.
Use the evaluated candle's timestamp and price for the signal, including the
latest completed candle even when its next-open simulated fill is unavailable.
Link a signal to an exit only through its corresponding simulated fill; unfilled
signals must never consume or replace a trade's entry in chart pairing. Profit
references and trade connectors use fill prices, while signal arrows keep the
condition candle's price.
Regression coverage for every new replay strategy must demonstrate that a second
qualifying candle is still returned while the simulated position remains open.

## Tab 11 execution-realistic replay and robustness disclosure

Tab 11 evaluates Ridge entry conditions on completed candles but simulates fills
at the next candle open. Signal arrows remain on the completed source candle;
paired paper trade markers and P&L use the next-open fill. Ordinary signal exits
are decided at a completed close and filled at the following open. Intrabar stop
fills remain at the configured stop price and are explicitly hypothetical.
Drawdown includes adverse high/low marks while a paper position is open.

Keep forecast horizon and minimum holding time as separate settings. Forecast
horizon defines the Ridge target label; minimum hold defines when a filled paper
or live position first becomes eligible for an ordinary signal exit. Matching
same-direction signals may extend the hold when the independent Hold Streaks
switch is enabled. Neither setting may suppress the position-independent
`entry_signals` stream.

The former **ETH Research Preset** (ETHUSDT 4h, confidence 52%, completed daily
MA100, long-only, three-bar hold) was rejected after expanded five-year testing.
Do not expose it as a preset or default, and do not describe any current Tab 11
configuration as validated or profitable. The header must retain a concise
robustness disclosure. After the 2026-11-30 cost-aware and multi-horizon search
also failed, Tab 11 has an intentional execution exception: the backend
promotion gate blocks new live entries until the full validation gate passes.
This is an always-active research safeguard, not a decorative strategy switch.
Configuration, replay, independent signals, reconciliation, and flattening must
remain functional, and an already tracked position must remain exit-capable.
Changing code or defaults must never migrate saved bot values or arm execution.
Preserve the dated correction evidence in
`docs/tab11-eth-validation-2026-11-27.md`.


## Binance Futures hourly replay

Use [Hold's monthly overlay](https://control.jiwonova.com/skhynix/binance-hourly-replay.html?strategy=hold#monthly)
as the shared layout for Hold, Confirmed turns and the five-coin HistGB
research proxy. Keep the year table, clickable
monthly return bands, overlaid daily equity paths, and KST calendar connected
to the same candles, moving averages, entry signals, position P&L, portfolio
equity, adverse drawdown and trade ledger. Preserve the coin and selected month
on reload. Keep partial periods explicit and compare complete months only.
The desk and replay both use the current Binance strategy and enabled flag
from the read-only strategy desk status endpoint. Show Active only for the
enabled strategy with fresh status and no warning. Distinguish an attention
flag from a clean active state. Clear the badge on stale or missing responses.
Keep the replay selection visually distinct and never send it to live controls.

# Account, chart, and time verification

These are mandatory basic checks for every affected trading tab after deployment,
including tabs that share a changed component or backend. Other agents must use
this checklist before reporting that the work is complete.

- **Account data:** Open the real account panel and compare equity, available
  margin, position quantities, entry prices, and applicable P&L with the
  authenticated read-only API for the same venue/account. Check dollar values,
  currency, units, and signs. Confirm that legitimate zero balances and no open
  positions are distinguishable from missing, failed, or stale account data.
  Cached or unavailable data must carry an explicit source/status and timestamp.
- **Actual chart rendering:** Inspect a screenshot of the price series, MA lines,
  populated price/legend values, and any affected secondary pane or markers.
  A mounted container, canvas, HTTP 200, or API bar count is insufficient. Check
  a fresh load, reload, navigation away/back, and interval switching. Include a
  returning user with saved collapsed chart/ancestor sections: entering the tab
  must reveal its main chart, and expand/collapse controls must work while locked.
  Ensure the
  displayed symbol and interval match the loaded data and the plot is visible
  within its price/time scales. Check for JavaScript errors.
- **Loading time:** Measure elapsed wall-clock seconds from the user action to
  usable account values and separately to visible chart data. Record the action,
  tab, symbol/interval, timings, and outcome in verification evidence. Measure a
  fresh load as well as a cached reload; cached content alone cannot establish
  that live data refreshed. Enforce any configured loading budget. Otherwise
  report the measured delays rather than silently accepting a slow response.
- **Clock and freshness:** Compare the current time with account update times,
  market/candle times, and displayed source timestamps. Check timezone conversion
  and seconds/milliseconds handling; use KST where the UI promises KST. Verify
  that candle spacing matches the selected interval and strategy signals use the
  latest completed candle, not a forming candle. Fetch time, market-data time,
  strategy evaluation time, and deployment time describe different events and
  must not substitute for one another. Expose cache age/staleness explicitly;
  unexplained future timestamps or old data shown as current fail verification.
- **Completion and failure:** Loading must resolve to usable data or an explicit
  bounded timeout/error with retry. Observe recovery after a transient failure.
  Empty charts, indefinite spinners, stale account values shown as current, and
  silent fallback to placeholder values are failures. Document unresolved issues
  instead of reporting a successful deployment. Never submit test orders or
  change live trading settings as part of these checks.

For multi-part terminal refreshes, account and position telemetry must render as
soon as its own request completes. Slower strategy-history reconciliation,
replay, or trend requests must not hold valid account data behind a combined
barrier. Read-only venue telemetry must use a shorter bounded deadline than
execution reconciliation and may reuse a recent authenticated account snapshot;
it must never force an additional fresh account read merely to obtain positions.


# Optional entry-count cap

The Binance and Lighter single-leg crypto terminals allow every integer entry
count from 1 through 100, plus Unlimited. This is a cap on simultaneously open
bot-owned entry tranches, not a limit on exchange position rows. Unlimited is
persisted and returned as `max_tranches: null`; it removes only the count cap.
Leverage/exposure, available margin, exchange validity, executable-quote checks,
order reconciliation, and recovery safeguards still apply to every entry.
Display Unlimited explicitly in the selector, status, and capacity summaries;
never substitute five, eight, zero, or the active count for a null limit. Save
through authenticated live configuration, preserve the existing configured value
on deployment, and never change live settings or place orders to verify this UI.

# Trade marker and P&L triangle styles

Tab 2 uses compact native vertical arrows: buy and cover point up in green, while
sell and short point down in red. Labels remain hidden at rest and appear only on
marker hover. Tabs 3–5 intentionally retain their established 8px horizontal
triangle contract: entries point right, exits point left, paper/replay triangles
are outlined, and actual-execution triangles are filled. Their hover or selection
also renders the paired P&L triangle and diagonal connector.

P&L triangles have translucent green fills for profitable trades and translucent
red fills for losing trades, for both paper and actual trades. Preserve the
existing selection/hover behavior. When actual net P&L is unverified, use neutral
gray rather than implying profit or loss. This marker-shape distinction is an
intentional venue-chart presentation exception; marker visibility, selection,
hover details, and P&L semantics remain shared interaction behavior.

# Entry-filter trend background

In Tabs 4 and 5, chart background colors must come from the same causal wider-trend
predicates that the selected strategy replay uses for entry, returned by the
backend as `entry_trend`. Green allows longs only, red allows shorts only, and
neutral allows both (or indicates OFF/UNAVAILABLE, explicitly labeled). Use OU's
configured EMA slope for OU and the completed-hourly gate for other strategies.
Show PAPER, venue, rule/timeframe, enabled state, and source candle time. Clear
colors immediately when replay settings change, while loading, or on failure;
never carry a prior strategy's trend shading into a new replay. Forming candles
and candles outside the replay coverage have no evaluated background. Separate
reference trend dropdowns must say reference; they do not configure live filters.
# Paper/replay refresh invariant

Across all trading tabs, live price, account, position, and P&L polling must not reset or recompute paper/replay results. Replay is recalculated only when its symbol, candle interval, strategy, enabled conditions, or thresholds change, or when the user explicitly reruns it. Keep the last completed replay visible (dimmed and labelled as updating when appropriate) until its replacement succeeds. Loading UI must identify the pending components rather than presenting an unlabelled blank surface.

## Cross-tab interaction contract

Tabs 2–5 use the same navigation, loading, chart viewport, history, marker, and replay interaction model. Venue and strategy differences must not change those mechanics. Linked chart panes must receive identical ordered timestamps; represent unavailable observations as whitespace instead of removing the timestamp. Entering a different terminal starts at the top of that terminal, while horizontal navigation centering must never alter the document's vertical scroll. Every shared-interaction change requires verification across all four tabs.

MA pivot guides render as pane primitives attached to the existing price
series. Hover must not call real chart-series `setData` or `applyOptions`: those
operations can synchronously emit another crosshair event in Lightweight Charts
4.2 and overflow the stack. Guides must not contribute data timestamps, autoscale
ranges or pointer hit targets. Draw using the current time/price transforms so
pan, wheel zoom, price-axis scaling and resizing move the guides with their MAs.
Mark interior crossings of each guide with its own MA using small arrows in
that MA’s color, reading from pivot toward hovered candle: ↑ when the guide
crosses from below the MA to above, ↓ for above to below. The arrow tip anchors
at the intersection. Tangencies without a side change have no crossing direction
and get no arrow; coincident spans and shared endpoints are excluded. General hover guides compute crossings in rendered coordinates. For the optional
MA Pullback pivot condition in Tabs 4–5, the selected MA instead uses the engine’s
canonical linear-price / ordered-candle-index geometry, then projects the same
crossing fractions through native chart coordinates. Zoom and price scaling must
never change condition verdicts. Hide guides and arrows on pointer leave and when
the owning MA is hidden. Flat runs require
a subsequent reversal before they qualify as a pivot; unavailable values must
not become zero-price pivots. Browser verification must exercise real pointer
hover, wheel, multi-step drag, price-axis scaling and linked-pane synchronization
in Tabs 2–5; unit tests of endpoint arrays alone cannot certify this interaction.
Tabs 4–5 MA Pullback present **MA pivot guide / last crossing arrow** as three
independently enableable entry conditions: MA7, MA24 and MA60 (all default OFF).
Enabled MA conditions are combined with strict AND semantics: every enabled MA
must be ready and permit the same candidate direction. A disagreement or an
unavailable enabled MA blocks entry. The shared lookback is 3–440 completed MA
points (default 120). Each rule needs `period + lookback - 1` completed price
candles, so warmup uses the largest enabled period. Use the most recent confirmed extremum in that exact trailing window:
the **last** crossing arrow determines the permitted side, even when the guide
slope points the other way. ↑ permits long and ↓ permits short. When there are
no arrows, a rising guide permits long and a falling guide permits short. The obsolete arrow-count control is removed. Count strict interior
side-changing crossings only; endpoints, tangencies and coincident runs do not
count. The relative tolerance is 1e-10 of the maximum absolute MA value in the
window. No pivot or insufficient data is UNAVAILABLE and blocks an enabled rule.
When it is the sole enabled MA entry condition, the pivot verdict chooses the
candidate side. Position/account state must never affect these signals.

All user-facing SMA period controls in Tabs 4–5 use the same dropdown contract:
MA7, MA24 and MA60 correspond to the three visible chart lines. Direction SMA
also offers “Use Pullback SMA.” MA acceleration, crossover, Pullback SMA, chart
Regime SMA and wider-trend SMA controls must not diverge into free-form numeric
fields or sliders. If a persisted legacy configuration contains another valid
period, retain it as a clearly labelled saved-custom option until the user
chooses one of the chart periods; never silently reset it during loading.

Show separate PAPER/LIVE long and short verdicts for MA7, MA24 and MA60, with
their enabled/OFF state, shared lookback, last arrow direction, diagnostic arrow
counts, slope and completed-candle KST timestamp. Preserve local
replay edits across refresh/strategy changes; Match Live explicitly replaces the
draft. Live settings pass through authenticated configuration, persist on disk,
and require pausing before changes. The entry quote recheck keeps the pivot on
completed prices while rechecking other entry rules against executable quotes.
The shared **Allow rising/falling guide when no arrow** switch is a real replay
and live setting. It defaults on for existing configurations. When off, an
enabled MA with no crossing arrow fails both directions instead of falling back
to the guide slope; evaluations report the fallback value so stale verdicts
from the opposite setting remain unavailable.
Lighter campaign child slices also require fresh passing completed-candle
pivot verdicts for every enabled MA, each with matching period, lookback and
`last_arrow_v2` rule version. Rule/parameter
mismatches must show UNAVAILABLE until an evaluation using the saved values
arrives. Older single-period `use_ma_pivot_direction` + `ma_pivot_period`
configurations map only to their previously selected MA. Older
`ma_pivot_min_arrows` settings/API arguments remain accepted only
for compatibility and have no effect on this last-arrow rule. Exits remain independent. When enabled, hovering the selected MA
uses that same bounded history and canonical arrows; hovering a forming candle
uses the latest completed guide. Other MAs/tabs retain general hover behavior.

Each MA also exposes an independent completed-close price-side entry condition:
below MA7/MA24/MA60 permits long and above it permits short. Each price-side
switch is a real replay/live setting with separate PAPER/LIVE direction verdicts,
the completed close, MA value, source time and `price_side_v1` rule version.
Every enabled pivot and price-side rule is combined by strict AND; an unavailable
MA or a disagreement blocks the entry. If price-side rules are the only enabled
directional rules, unanimous below/above results select long/short respectively.
Lighter campaign child slices must recheck every enabled price-side verdict from
the latest completed candle before submitting another slice.

Run `HYPERION_VERIFY_INTERACTION=1 node scripts/verify_live_charts.mjs` and inspect
the saved hover/scaled screenshots. The frontend deploy script enables these
interaction checks by default. Runtime JavaScript exceptions fail verification.


Tabs 4 and 5 default the hourly wider-trend regime to **simple MA60 slope**.
Compare the latest completed hourly MA with its value one completed hour earlier;
rising permits longs, falling permits shorts, exactly flat permits both. Require
at least period + 1 completed hourly closes; missing history is UNAVAILABLE. The
`Regime MA` replay field adjusts the period (2–120) and the existing macro-condition
switch enables/disables it. Deploy saves that period through authenticated bot
configuration; status and replay/live matching include it. OU retains its own
independently adjustable EMA-slope condition and labels.

Every non-MACD crypto strategy that evaluates the hourly wider-trend entry condition must
show its shared switch as **Wider trend filter · completed 1h MA slope**, alongside
its own PAPER PASS/WAITING/OFF verdict. Dedicated strategy panels must not hide
this real rule. The period is adjusted in the chart's Regime MA field and is saved
with the switch through authenticated strategy deployment. OU uses its own
visible EMA-alignment switch; never override it from a hidden inherited switch.
Tab 5 MA Stack intentionally bypasses the hourly filter: label it N/A, disable
the unused hourly period input and retain the 5m full-stack/diff rules.

Tabs 4 and 5 MACD strategies may explicitly select **Chart MA slope**, **Chart MACD-H
zone + slope**, or **Hybrid** for that same wider-trend condition. Both indicators use the
same completed candle array and interval as the strategy chart (5m in the live bot; the
selected interval in replay), never a separately sampled hourly series. The MA, MACD fast,
slow, and signal periods are independently adjustable and saved. BULL / long ok requires the
MACD histogram to be below zero and rising; BEAR / short ok requires it to be above zero
and falling; otherwise it is neutral. The configured confirmation count applies causally
to consecutive completed chart candles. Hybrid requires both the completed-chart MA slope
and completed-chart MACD-H regime to agree. All values persist in authenticated live
configuration and must be reported in status and used identically by replay. The replay
background, PAPER condition badge,
LIVE evaluation, and source timestamp must all use the selected predicate; neutral direction
permits neither side rather than fabricating a trend.

The **MACD Zero Cross** strategy is an intentional exception to the wider-trend
filter above. It has exactly two independently switchable completed-candle
conditions: histogram zero cross (`−→+` for long, `+→−` for short) and signal
line on the origin side (`< 0` for long, `> 0` for short). Histogram crossing is
enabled by default; the signal-line origin filter is optional and defaults OFF.
Saved live configurations retain their existing choice until changed through
authenticated configuration. It exposes adjustable
MACD fast, slow, and signal periods, but no macro/MA regime control. The opposite
histogram cross exits one owned tranche; reverse entry must independently satisfy the entry pattern. Replay entry markers come from the
position-independent `entry_signals` stream, while fills and exit verdicts may
still depend on simulated or live position state.

MACD period controls in Tabs 4 and 5 must drive the plotted MACD, its period legend,
replay signals, and the authenticated live deployment payload together. Editing
Fast / Slow / Signal updates the paper chart; saving live settings still requires
unlocking, pausing the bot, and deploying the selected strategy.

MACD Fast / Slow / Signal replay drafts persist through the authenticated bot
state, isolated by terminal and strategy. Refresh and strategy remount must
restore the saved draft ahead of generic defaults. Until that state arrives,
the controls and MACD pane must show a loading/unavailable state and must not run
a replay with hard-coded fallback periods. Explicit Align to saved bot thresholds
replaces the draft. Draft persistence must never change live bot configuration
or enable trading.

## Single-leg net take-profit and stop-loss exits (Tabs 4 and 5)

Every strategy in Tabs 4/5 exposes a separate optional **Net take profit** exit,
default ON at 0.20%, adjustable 0.01–100% of the matched entry notional (not margin
ROE). Existing signal exits remain active. The same controls drive replay and
authenticated live deployment; browser drafts persist and explicit Align replaces
them. The separate **Net stop loss** control defaults OFF with a 0.20% threshold.
Enter a positive loss percentage in the same 0.01–100% range. The stop triggers
when net return is at or below the negative threshold. Both controls show PAPER
and LIVE PASS/WAITING/OFF/N/A/UNAVAILABLE, source and KST timestamp.

Tab 5 additionally offers **Fixed / Trail** inside Net stop loss. Fixed preserves
the initial negative net-P&L threshold. Trail keeps that fixed floor until the
adjustable activation profit is reached, then ratchets the floor behind the best
position-scoped net return by the adjustable distance. The adjustable minimum
ratchet suppresses smaller updates; a new campaign starts with no inherited
peak. Paper evaluates the same rule on completed closes and labels that source.
Bot-managed live exits use executable quotes each daemon tick. With native
Lighter protection enabled, the daemon tightens only the outstanding stop child
in place, preserving its OCO take-profit sibling and client IDs. Persist a
pending modification before submission; ambiguous outcomes block risk until a
fresh authenticated order row proves the old or new trigger. Native activation
and peak status use the Lighter mark price and must be exposed with source/time.

Live checks executable bid for longs / ask for shorts on each daemon tick, before
completed-candle deduplication. Match the latest owned tranche first; if Lighter
minimum order size requires merging dust, test the exact merged reduction's
weighted basis and allocated entry fees. Recheck with the final executable quote
and quantity immediately before submitting a reduce-only exit. Never close foreign
inventory. Default ON also applies to existing bot state lacking these new fields.
For Lighter single-leg strategies, a below-minimum strategy exit retains the
tracked lot and still allows a fresh, eligible entry on the same side. If an
eligible opposite signal encounters a below-minimum exit, one opposite order
can net the verified bot-owned remainder and open the sized entry. It requires
an exact inventory match and resolved protection. The pending intent records
the close quantity, and confirmed fills consume the old lot before opening any
new quantity. Ordinary reducible positions still use reduce-only exits before
reentry. Venue minimums and reconciliation remain execution safeguards.

Net return = (directional fill-to-quote P&L − allocated confirmed entry commissions
− expected exit commission) / matched entry notional. Binance reads signed
commissionRate and reconciles entry commissions from complete USDT userTrades.
Lighter Standard account type 0 has zero execution fees; other account tiers
currently show fee UNAVAILABLE and skip this exit rather than assume zero.
Funding is excluded. Missing fees make these net exits unavailable. Other signal exits remain active.

Paper checks completed candle closes, with the current account taker rate applied
to both entry and exit as an explicit estimate. It does not reconstruct historical
fee tiers or intrabar book prices. Missing fee lookup shows UNAVAILABLE. Paper
entry_signals remain position-independent; summary/triangle P&L retains the existing
pre-fee basis, while net take-profit and stop-loss trades additionally return net_pnl_pct. Do not
present that paper gross summary as realized account net P&L.

The price chart P&L ladder includes a red stop line only while Net stop loss is
enabled. Paper and historical-marker ladders derive the initial fixed threshold
from the active replay draft and the same estimated round-trip fee basis as the
green profit levels. A live open position uses the saved bot rule and, when an
authoritative evaluation is available, its matched quantity, entry notional,
allocated entry fee, exit fee rate, and current trailing target. Tab 5 therefore
labels an activated ratcheted floor as `TRAIL`; before activation it shows the
configured initial `STOP`. Disabled or unpriceable stops render no line. Tabs 2
and 3 do not expose this single-leg net stop rule and must not fabricate one.

## 5-minute MACD signal second-difference direction regime (Tabs 4 and 5)

All single-leg strategies expose an additional optional entry filter, default ON:
compute `Δ²S = Sₜ − 2Sₜ₋₁ + Sₜ₋₂` from the MACD signal line on the latest three
**completed 5m candles**. Positive Δ²S permits LONG entries only; negative Δ²S
permits SHORT entries only; exactly zero or unavailable permits neither.
Fast/Slow/Signal are independently adjustable (default 20/60/9)
from the selected strategy/chart MACD. The switch and periods persist through the
authenticated bot config and are reported in strategy_params. Replay drafts may
persist in the browser; deploying saves live, explicit Align restores live values.

Show separate direction-correct LONG/Δ²S-positive and SHORT/Δ²S-negative PAPER and LIVE
PASS/WAITING/OFF/UNAVAILABLE states, exact periods, the three signal values,
both first differences, second difference, and completed-5m source timestamp in KST. Replay background uses this 5m entry filter
when enabled; the other strategy conditions remain independently evaluated.
Replay maps each chart bar to its completed 5m Δ²S value.
Never use the forming 5m candle or let future data change old signals.
Retain legacy `use_hourly_hist` and period API keys for saved controls so existing
settings are not reset; return source `COMPLETED_5M_MACD_SIGNAL_SECOND_DIFF` plus
the signal and difference values. Do not label a cached old-rule evaluation as the new rule.
Hourly direction is evaluated independently of inventory for entry_signals.

This filter is entry-only: keep every existing signal, emergency and net-profit
exit active. Recheck current completed-hour direction immediately before **every**
entry order, including each persisted Tab5 campaign piece. Cancel a campaign when
its direction is no longer allowed by this filter or saved Long-only/Short-only
mode. Missing hourly data blocks new entries without suppressing exits.

The earlier MACD Zero Cross and Tab5 MA Stack exceptions bypass only the older
MA/zone-based wider-trend gate; this separately labeled hourly histogram-slope
filter applies to them as well.

### MACD Zero Cross exits: histogram only

For Tabs4/5, LONG exits on a completed histogram +→− cross; SHORT exits on −→+.
Signal-line sign and hourly direction are entry-only and never gate this exit.
The exit has an independent persisted `use_macd_hist_exit` switch (default ON),
separate from entry's `use_macd_zero_cross` and `use_macd_signal_zone` switches.
Show both directional exit labels and PASS/WAITING/OFF/N/A. Remove the old
exit-signal-zone row. Replay and live use the same evaluator. Existing reduction
sizing is unchanged (one owned LIFO tranche per signal), and reverse entries still
require the full entry pattern and hourly gate. Existing take-profit stays active.


### Grouping conditions in Tabs 4 and 5

Use the common terminal condition layout in both single-leg tabs: **Entry
conditions** contains the selected strategy's entry switches and the hourly
signal second-difference direction filter; **Exit conditions** contains the strategy's exit
rules and net take-profit. Keep optional strategy rules separate from
**Execution safeguards & live deployment**, which contains account capacity,
leverage, margin, recovery/reconciliation and authenticated deployment controls.
Shared MACD reversal pattern switches also govern opposite-position exits;
explain this relationship in the exit section without adding duplicate switches.

Move existing controls rather than cloning them. Preserve input identity, drafts,
listeners, authentication locks and saved live settings when rebuilding a
strategy panel. Put PAPER and LIVE verdicts next to the condition where a dedicated
row exists; otherwise list verdicts within the matching entry or exit section.
Always show the source candle time. When selected replay and saved live strategy
differ, label the difference and clear inline live verdicts instead of showing a
prior strategy's PASS. The layout change must not change trading predicates,
entry signals, execution safeguards or sizing.

Do not hide an entire inherited condition card until extracting any real shared
rules used by the selected strategy. In particular, wider-trend switches for
non-Zero-Cross strategies must remain in Entry conditions. Hide only unrelated
legacy rules; preserve the original shared inputs and handlers across switches.


### Replay condition loading readiness

Tabs4/5 loading completion must use the current parameter-matched condition
result, never a retained chart background. Keep Conditions + signals pending
through a replacement request when settings change in flight. If a response is
discarded, fetch the current settings instead of leaving conditions empty.
A prior completed request key cannot suppress retry when its result is missing.
Abort replay requests after 30 seconds and show UNAVAILABLE with a Rerun Paper
retry instruction; keep live condition verdicts separate. A successful response
without completed-candle condition data is unavailable, not complete. After a
replay settles, clear residual condition-value loading dots: show Not reported
for a separate measurement absent from the response, never a fabricated value.

### Complete strategy-switch inventory

Use `TerminalCommon.inheritedStrategyConditions(mode, prefix)` as the single
source for inherited switch visibility, labels, replay verdict keys and live
verdict placement in Tabs4/5. Dedicated OU/MACD and Tab5 MA Stack controls remain
in their corresponding entry/exit groups. Preserve the full set of existing
switches consumed by each evaluator: Grid/Custom/Adaptive8; MA Acceleration5;
Golden/Death Cross6; Tab4 MA Stack6 inherited plus its dedicated diff controls;
Tab5 MA Stack uses its four dedicated controls. MACD Zero Cross has its three
specific switches, plus shared hourly and take-profit controls. Do not attach
Grid/Z/spacing predicates to MACD merely to restore the old visual checklist.

Test the real `setParadigm` lifecycle across every strategy and verify every
supported inherited switch in both ON and OFF states against both replay settings
and the live deployment payload. A test of a visibility helper alone is
insufficient. Unsupported inherited rules remain unselected even after polling;
account safeguards belong in their separate real execution controls, without
fake optional switches. Direction-specific entry alternatives must be labeled as
such instead of implying every long and short trigger must pass simultaneously.


### Histogram-only entry default (Tabs4/5)

MACD Zero Cross defaults to H crossing −→+ for long, +→− for short, without a
signal-line sign requirement. Keep `use_macd_signal_zone` as a real optional
switch, default OFF consistently in fresh bot configuration, evaluator dispatch,
replay API and UI. Preserve an existing saved ON value when loading state; a
new default must not silently migrate live settings. Saved changes persist via
the authenticated bot configuration. The hourly histogram-direction entry filter
continues independently, and histogram-only exits, net take-profit, position
sizing and execution safeguards are unchanged. The MACD signal period/line still
forms part of calculating H; only its separate entry-zone predicate is optional.


### MACD histogram momentum-turn entries (Tabs4/5)

Offer **MACD ΔH Turn** (`macd_hist_turn`) alongside the existing Zero Cross
strategy. Let H be the selected MACD histogram on completed chart candles and
ΔH_t = H_t − H_(t−1). Long requires previous ΔH ≤ 0, current ΔH > 0 and current
H < 0. Short requires previous ΔH ≥ 0, current ΔH < 0 and current H > 0. A flat
previous delta may turn positive/negative; a flat current delta is not a turn.
The strict H-zone requirement excludes H = 0. Use three completed histogram bars,
no forming bar, future bar, inventory, balance, capacity or recovery state.

Give ΔH turning (`use_macd_hist_turn`) and histogram zone (`use_macd_hist_zone`)
independent real switches, both default ON. Retain the optional signal-line sign
filter default OFF. Add a fixed-timeframe completed-5m MACD signal-slope entry
condition (`use_macd_signal_slope_5m`), default ON: S_t > S_(t−1) for long and
S_t < S_(t−1) for short, using the strategy's adjustable Fast/Slow/Signal
periods. It is independent of the selected chart interval; flat or unavailable
5m signal data waits instead of passing. Show separate PAPER/LIVE
PASS/WAITING/OFF/UNAVAILABLE verdicts for `entry_histogram_delta_turn`,
`entry_histogram_zone` and `entry_signal_slope_5m`, plus current H,
previous/current ΔH, previous/current 5m S and both source candle times in KST.
Each checkbox change schedules one replay. New mode drafts inherit current MACD
periods when first selected, then keep their own adjustable/saved Fast/Slow/Signal
values.

Pausing execution does not pause MACD condition telemetry. While a MACD bot is
paused, continue evaluating completed venue candles in read-only mode, label the
snapshot `READ-ONLY (BOT PAUSED)`, and never submit orders or advance the bot's
last-executed candle. This keeps LIVE PASS/WAITING and source timestamps honest
without turning a paused bot back on.

Bot status must return saved strategy configuration and the latest condition
snapshot without waiting for exchange trade-history reconciliation. Refresh
realized-P&L history automatically through independent read-only workers, using
server credentials, isolated clients and a separate thread/event loop. Label
history stale until a successful read; authentication/history failures must not
become fresh empty history. Do not launch reconciliation from the lightweight
status route: synchronous signer work can starve its API event loop even when
wrapped in a background coroutine. Merge verified rows onto current history
without hiding newer fills or replacing live positions. Match partial fills by
account-side client ID and preserve each tracked entry’s P&L basis; account
average-cost P&L cannot silently replace it. Slow P&L history must not blank
current LIVE conditions. Explicit authenticated order/inventory reconciliation
remains separate from automatic read-only P&L verification.

Tab 5 account and position cards must render from the latest authoritative
Lighter account stream or last successful REST snapshot without waiting for a
new exchange request. Show the account source timestamp and label snapshots
older than 15 seconds `STALE`; never stamp the HTTP response time onto old
balances. A stale/missing snapshot schedules one coalesced REST refresh, while
the current UI response remains bounded. Stale account data disables live-order
availability but remains visible instead of becoming a fresh zero or an HTTP
proxy timeout.

On Tab 5 activation, chart loading may remain parallel, but automatic paper
replay must wait until an account snapshot has rendered. If the first account
read fails, leave replay idle so the bounded account retry has a quiet API
window; start replay automatically after that retry succeeds. Manual replay
remains available once the terminal is usable. The account snapshot alone uses
a 35-second client deadline so severe production CPU contention does not turn a
valid but slow snapshot into a false unavailable state; other reads retain the
standard 20-second bound. Once an authenticated account snapshot has rendered,
a later refresh failure keeps those values visible as an explicitly stale
snapshot with the failed-refresh reason and retry state; it must not replace
known balances or positions with dashes or zeros.

The completed-5m MACD signal second difference remains an independent entry-direction filter.
Exits use the opposite ΔH turn and H zone: close long when previous ΔH ≥ 0,
current ΔH < 0 and H > 0; close short when previous ΔH ≤ 0, current ΔH > 0
and H < 0. Give the exit turn (`use_macd_hist_exit`) and exit H zone
(`use_macd_hist_exit_zone`) separate switches, both default ON, and separate
`exit_histogram_delta_turn` / `exit_histogram_zone` verdicts. Each signal exits
one owned LIFO tranche. Net take-profit remains an independent exit; optional
entry switches, signal-line sign and hourly entry gating do not gate exits. Live and replay dispatch to the same evaluator and expose position-free
entry_signals for every completed match. Existing Zero Cross and other strategy
predicates are retained. Saving the new mode to a running bot uses authenticated
configuration while paused; a code deployment alone must not migrate a saved
live strategy mode or submit orders.

On Tab 5, a paused bot may switch between `macd_zero_cross` and
`macd_hist_turn` while retaining tracked inventory: both use the same single-leg
LIFO lots. Preserve quantities, entry prices, fees and execution history exactly;
the newly selected rules manage those lots after resume. This configuration
change submits no orders. Pending orders or inventory recovery must be resolved
first. Retain the flat-inventory requirement for symbol changes and switches to
other strategy families.

### Tab 5 native conditional protection

`use_native_protection` is an authenticated live execution option, default OFF
for existing configurations. It does not change entry signals or paper fills.
When enabled, each confirmed entry slice receives reduce-only native Lighter
TP/SL orders using the existing adjustable net TP/SL targets. Both enabled exits
form an OCO group; one enabled exit is a standalone conditional order. Entry and
estimated exit trading fees enter trigger calculation; funding is excluded.
Triggers are not guaranteed execution prices: IOC slippage protection may leave
unfilled inventory. Reconcile partial fills to the owning slice, cancel remaining
children, and protect the residual on the next bot tick, including while paused. Native fills are
attributed to their entry slice rather than an unrelated newer LIFO slice.

Persist child client IDs before submission. Missing/ambiguous orders must block
new risk rather than be blindly resubmitted. Resolve and confirm cancellations
and racing fills before strategy/manual reductions; re-protect remaining lots
after a confirmed reduction. Protection remains on exchange during pause and
reconciliation continues while paused. Restart must reconcile protection before
checking inventory. Users may save native protection while paused with existing
inventory; persist pending activation and enroll those slices only on explicit
resume. First activation places no orders until resume. Changing active native TP/SL
while paused uses Save & Deploy to cancel, confirm and replace protection one
slice at a time without flattening inventory. Account for racing fills and
protect only residual owned quantity. Journal remaining replacements before
cancelling; an incomplete update blocks resume and requires retrying Save &
Deploy. Preserve other slices’ working orders on failure. Disabling cancels
tracked native exits; never cancel unrelated exchange orders. Show these effects
in the confirmation and native status, including that replacement exits may
trigger immediately if their targets are already reached. Use an identical explicit expiry for both
OCO children. Exchange capacity/unknown outcomes still block unsafe submission.
Before every Tab 5 entry fill, native protection must read the authenticated
account tier and the complete active-order set for the selected market. Count
venue-pending TP, SL and TWAP orders from the whole account, including orders
created outside this bot, and reserve one slot for each enabled native child.
If the next slice cannot fit, withhold the entry before submission, end the
campaign as an execution-safety capacity stop, and show the used/limit/free
capacity separately in native protection status. This venue safeguard is not a
strategy condition and must never suppress the independent entry-signal stream.
Keep the native execution option inside Exit conditions alongside TP/SL across
strategy switches. Preserve unsaved browser drafts across reload, distinguish
them from the saved live state, and save native protection through the same
authenticated Save & Deploy action as the other exit settings. Do not add a
separate per-condition save button. Show save errors inline and retain drafts
until the server confirms the saved configuration. The UI labels it live-only, displays
protected/owned slice counts, exchange check time in KST, and errors. Paper
completed-close results cannot certify native trigger or intrabar performance.
Deployment verification never submits test orders or enables native protection.


Native submission recovery must journal the signed transaction hash, nonce and
submission deadline before broadcasting, preserving the first submission error.
Missing order rows alone never authorize a retry. A missing, never-confirmed
group may be retired only after its verified signed deadline plus a safety
margin, fresh absence of every child, complete authenticated trade-history
coverage with no matching fills, and an exact fresh position/ownership match.
Unknown legacy deadlines require separately verified evidence; never invent a
deadline automatically. Archive the retired attempt, keep the bot paused, and
mark protection pending explicit resume. History/authentication failures must
remain unavailable, never become empty-history evidence. Confirmed working
orders must clear only their own stale error, preserving unrelated recovery.
Native exchange order timestamps may be seconds; normalize to milliseconds
before creating fill events. The Reconcile control must recognize native
protection errors even when ordinary market-order recovery is false.

Paired-venue recovery must reconcile the actual reduced tranche, including
non-newest slices selected by emergency exits. Persist the owning `tranche_id`
before submitting reduction legs. Legacy intents without that ID may match only
one tranche by direction and both confirmed quantities; ambiguous matches remain
blocked. Require both full fills and fresh residual exchange positions matching
the remaining ledger before recording the exit and clearing recovery. Reconcile
exactly once, retain the other tranches, and preserve the paused/enabled state.


Completed paired reductions must also reconcile automatically in the worker,
including after restart and while paused. Automatic recovery is read-only:
confirm both full fills, identify the owning tranche, verify residual exchange
inventory, then record the exit once. Never retry a missing leg or enter a trade
in that recovery tick, and never enable a paused bot. Incomplete/ambiguous
executions remain blocked. Throttle recovery reads to avoid hammering venue
rate limits; a disabled worker without pending execution must not touch the
exchange. Explicit operator recovery retains its separately guarded repair path.

## Multi-Span MACD condition matrix

The Multi-Span paper replay organizes MACD conditions as a symmetric matrix.
Rows are **MACD-H** (histogram) and **MACD-S** (signal line); columns are
**v sign**, **Δv sign**, **v cross**, **Δv cross**, and **Δ²v sign**. The same
matrix appears independently for LONG and SHORT on every timeframe. On narrow
screens the matrix scrolls horizontally instead of changing column meaning or
dropping conditions.

Every matrix cell is a real, independently toggleable replay rule:

- `v sign` compares the completed value to zero, except MACD-H value may use the
  applicable adjustable LONG/SHORT histogram threshold.
- `Δv sign` compares `v[t] - v[t-1]` to zero.
- `v cross` requires a strict completed-candle zero crossing (`-→+` or `+→-`).
- `Δv cross` applies the same strict crossing test to the first difference.
- `Δ²v sign` compares `(v[t] - v[t-1]) - (v[t-1] - v[t-2])` to zero.

The sign control in each cell changes the actual predicate and must update the
replay, chart condition highlights, independent `entry_signals`, source
summary, and PASS/WAITING state. Cross cells show the measured previous-to-current
transition and use `+CROSS`, `−CROSS`, or `NO CROSS`; sign and curvature cells
show their measured values. Missing warm-up data is UNAVAILABLE, not a false
PASS. New cells default OFF, and the legacy Full Wave preset keeps its prior
rule set so adding the matrix does not silently change an existing preset.

## Multi-Span MA20 ride and hang condition

The Multi-Span paper replay exposes one fixed-direction condition per timeframe:
**MA20 Ride** is LONG-only and **MA20 Hang** is SHORT-only. Do not expose a sign
button that can reverse those meanings. Both rows default OFF and use completed
candles only; Parabolic prediction is unavailable whenever either row is enabled.

The detector normalizes MA20 slope with Wilder ATR. Every applicable input is
adjustable and persisted: ATR period, MA20 slope lookback, minimum absolute slope
in ATR units, and optional MA20/MA50 ordering. Ride requires the prior completed
close at or above its MA20 followed by the current completed close below its MA20,
a positive MA20 slope at or above the configured threshold, and MA20 > MA50 when
ordering is enabled. Hang is the exact bearish counterpart: the prior completed
close at or below its MA20 followed by the current completed close above its MA20,
a sufficiently negative MA20 slope, and optional MA20 < MA50. Merely remaining
below or above the MA does not emit another match; the completed-close crossing is
the event.

Each row reports PAPER PASS/WAITING/OFF/UNAVAILABLE from the replay predicate,
including the previous/current close-to-MA transition, measured slope, MA
ordering, and the completed KST timestamp. Chart condition columns and Ride entry
arrows use the same detector. Every completed Ride match belongs in
`entry_signals` even while a simulated long is open; position state may suppress
fills but never Ride markers.

## MACD signal-regime and streak entry condition

Tabs 4 and 5 expose the same optional MACD signal-regime condition
in all four MACD strategies and MA Proximity. The MA Proximity panel includes
the applicable MACD fast, slow, and signal periods beside the regime controls.
It is an AND entry gate and defaults OFF. A negative/red completed signal-line
regime permits only short candidates; a positive/green regime permits only long
candidates. By default the regime sign is the entire rule: historical streak
statistics are informational and do not delay an otherwise matching entry.
An independently adjustable “streak-exhaustion timing” switch can additionally
require its thresholds. It never reverses the regime direction. Neither rule
gates exits or reads positions,
balances, tranche capacity, recovery, or account state, so the independent
`entry_signals` stream remains position-invariant.

When the 5-minute MACD signal second-difference entry-direction gate is enabled,
the price and MACD panes on Tabs 4 and 5 both shade that governing completed-5m
regime as a strength spectrum: positive Δ²S is green/LONG-only and negative Δ²S
is red/SHORT-only, while color opacity increases with the absolute Δ²S magnitude.
Normalize visual strength against the 90th percentile of the currently returned
finite magnitudes so a single outlier does not wash out the remaining history.
This spectrum is informational and must not introduce an unconfigured trading
threshold: every nonzero sign continues to permit its corresponding direction.
The legend and MACD summary must explicitly say `5m MACD Δ²S`; chart-interval
signal-line shading must not overwrite it during scroll, resize, or refresh.
When the 5m gate is disabled, both panes shade the displayed signal-line
runs instead. Positive values are green, negative values are red, and zero or
missing values are unshaded. The current and previous same-sign runs retain
their comparison outlines and length summary.

The current streak uses only completed chart-interval MACD signal values. Its
reference distribution is the adjustable number of prior completed streaks of
the same sign. Show the current length, most recent same-sign completed length,
sample count, empirical percentile, and Laplace-smoothed next-bar reversal
hazard `(ended_at_length + 1) / (survived_to_length + 2)`. Users can adjust the
history count, minimum samples, minimum percentile, minimum reversal probability,
and whether the signal must also turn toward zero. Hide these thresholds while
streak timing is OFF and state explicitly that the regime is direction-only.
Insufficient samples or an unavailable completed source fails closed only when
streak timing is enabled. PASS/WAITING/OFF and the completed candle time must
appear for paper and live status. This is a historical exhaustion estimate, not
a guaranteed reversal countdown.

## ETH 5m / 1h / 1D alignment research tab

The ETH Alignment tab is a research visualization, not a live trading terminal
and not part of the Tabs 2–5 venue-parity contract. It must say `RESEARCH ONLY`
prominently and must not show an account, live-status badge, or order control.
The loaded tape is public ETHUSDT 5-minute candles, with completed 1-hour and
1-day candles, covering 45 days of warmup plus the latest 30 days. Half-year
folds and the holdout from 2026-06-01 describe the longer tape scored once.
The rule was fixed before that run. Control edits recompute only the loaded
window.

The full strategy structure remains expanded near the top. Direction on each
timeframe is the completed close versus an SMA of that timeframe's completed
closes, including the current bar. The shipped length is 20. A 5-minute bar
emits a long signal only when every enabled timeframe is up, and a short signal
only when every enabled timeframe is down. A flat or mixed set emits nothing.
The 1-hour and 1-day signs use a source bar only after its close time is at or
before the 5-minute decision close. Each timeframe, each side, the 5-minute
exit, the MA length, and the round-trip cost are real controls. Turning every
timeframe off, or both sides off, emits no signals. There is no fitted model.

The paper fill is the next 5-minute open. The exit is the next 5-minute open
after the completed 5-minute sign disagrees with the open position, including a
flat sign. The daily sign blocks the opposite entry and does not itself close
the trade. One fill is open at a time. A flip that is also the opposite signal
reverses at the same next open. The shipped cost is 0.5 bp round trip.

Controls recompute the loaded tape's independent entry stream, fills, exits,
equity, markers, and metrics. They do not rewrite the frozen fold table or the
holdout row. Show PAPER PASS/WAITING/OFF/UNAVAILABLE for the latest 5-minute,
1-hour, and 1-day close-versus-MA states and for the aligned entry, with the
completed source time. The 5-minute exit shows N/A without an open paper
position and ACTIVE while one is open.

Entry arrows come from `entry_signals`. An open simulated fill may suppress
another fill and must not suppress a signal. The disclosure states the
development fill count, fills per week, mean net basis points, how many
development folds were positive, and the untouched holdout mean. It must not
present the alignment as live-eligible. The loaded 30-day window sits inside
the holdout and is not a second confirmation. Funding is not modeled.

The earlier 1-minute fade remains in the repository as research history. It is
no longer the Tab 12 screen.

## Lighter ETH spread skim research tab

The Lighter Spread tab is a research visualization for the Lighter ETH
perpetual, not a live trading terminal and not part of the Tabs 2–5
venue-parity contract. It must say `RESEARCH ONLY` prominently and must not
show an account, live-status badge, or order control.

The loaded tape is public Lighter ETH trade prints. A print emits a long
signal when it is a sell, the latest buy print is inside the age limit, and
the implied spread is inside the quiet-book cap. A buy print emits the short
signal on the same terms. The paper order joins that fresh price. The shipped
queue fills only when a later print trades through the quote. The maker target
is the other touch from the signal. A scratch takes the next print after the
scratch time plus the taker delay. Each of those controls, both sides, both
fees, and replay leverage are real switches and recompute the loaded tape.
Turning both sides off emits no signals. There is no fitted model.

The perfect-fill ceiling is a separate arithmetic panel. Its inputs do not
change the replay and must not be labeled as the scored result. The hour table
is frozen from the downloaded window. This window is not a six-month holdout.
Entry arrows on the latest ten minutes come from `entry_signals`. An open fill
may suppress another fill and must not suppress a signal. Funding and queue
size ahead of the quote are not in the public print, so the through-fill is
the queue handicap the replay can actually apply.

## Historical Matches research tab

Historical Matches is read-only analog research, with no account or trading controls.
Its selected Binance spot/perpetual source is independent of the live bots. It compares
completed multi-timeframe MACD states and ATR-normalized shapes with the current
completed snapshot, excludes analogs whose full one-day outcome reaches the query,
and ranks before reading subsequent returns. Outcomes assume the next 5m open,
selected side, and the explicitly editable round-trip cost; funding is excluded.
The 10 bps cost default is a research assumption, not an authenticated fee rate.
Separated examples may still have overlapping outcomes and are not independent
validation samples. Show the completed query time, source, load time, and bounded
fetch errors. Price/MA and MACD plots share navigation inside this research tab.

Historical Matches displays the current setup and **every returned match** together
in a responsive chart gallery. All price/MA and MACD panes must share the common
`StrategyExecutionChartController` time-scale and crosshair links. They use the
same ordered 5m elapsed-time grid, with whitespace for unavailable quotes. The
exact completed setup time is 0; coarser candles may straddle that line. Keep
actual KST dates in each card and the hovered timestamp. Price axes remain
independent because historical price levels differ. This elapsed-time axis is an
intentional research-tab exception to the trading tabs' absolute KST time axes.
Match selection, cost edits, resize, and navigation away/back must preserve the
shared viewport. Interval changes must retain the same elapsed-time window.
Dispose all charts, observers, and synchronization subscriptions when replacing
the gallery; no detached or hidden charts may keep driving its viewport.

The gallery reads public candles from the explicitly selected Binance spot or
perpetual endpoint, with the site's candle proxy as fallback. Both paths must use
the same symbol, interval, limit, and historical end time; never silently change
market when retrying. Public requests omit account credentials. Parent cancellation,
per-request deadlines, completed-candle validation, and the overall loading timeout
apply to both paths. An empty proxy response is an error, not a valid empty chart.


## Burst HistGB tab (`sz_r48_gb_percoin_cv`, 5-coin Binance Futures)

The **Burst HistGB** tab (`burst-gb-tab.js`, `backend/burst_gb_strategy.py`, `backend/burst_gb_bot.py`, `backend/burst_gb_models.json`) implements the 5-coin (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `DOGEUSDT`) 1h burst sniper sized by 1-per-coin `HistGradientBoostingClassifier` trees exported to pure JSON (`0.00e+00` parity against scikit-learn, zero `sklearn`/`scipy` dependency at runtime).

- **Universe contract:** `XRPUSDT` is fetched strictly for cross-coin median/breadth features to match training 1:1 and is never traded.
- **Model provenance & zero-leakage routing:** Completed bars strictly before `2026-12-16 00:00:00 UTC` use `fold_2026` (trained on `2022–2025` with a 7-day purge gap). Live bars on or after `2026-12-16 00:00:00 UTC` use `live_2027` (trained on `2022–2026`). The UI header keeps a concise disclosure noting that the 5-year CV study's `2022–2025` folds saw later years during training while `2026` was forward-in-time.
- **Data contract:** Evaluates entry conditions strictly on completed UTC 1h candles (`1h` + `5m` taker buy/sell quote volume + `8h` funding rates). The latest forming 1h candle is surfaced separately and never used for signals.
- **Condition controls & safeguards:** Every optional entry, sizing, and exit predicate (`z4_gate`, `qr4_gate`, `room_gate`, `ml_prob_gate`, `ml_sizing`, `kelly_vol`, `tp_exit`, `max_hold_exit`, direction filter, and per-coin toggles) is independently toggleable with editable thresholds and displays both `LIVE` and `PAPER` `PASS`/`WAITING`/`OFF`/`UNAVAILABLE`/`N/A` badges. Edits immediately affect `GET /api/burst-gb/replay` without mutating live config; persisting live changes requires authenticated `POST /api/burst-gb/config`. Always-active execution safeguards (fresh account telemetry, account-wide gross leverage cap defaulting to `4.5×` with `1.0×` scale and `2.5×` per-coin cap, `1.25×` initial margin buffer, order-book spread & `exchangeInfo` lot filters, position reconciliation, cross-bot conflict check, and duplicate-bar guard) are shown separately without decorative switches and labeled as live-only.
- **Entry-signal invariant:** `run_paper_replay` returns all qualifying completed 1h candles in `entry_signals` without consulting simulated position state, and chart entry arrows are rendered strictly from `entry_signals` (distinguishing `entry signals` from `simulated fills`).
- **Arming & safety:** Starts `enabled: false` (`OFF`). Arming requires terminal authentication plus `confirm_live_trading: true` and an explicit browser confirmation dialog. Emergency Flatten closes all bot-tracked positions with `reduce_only=True` and pauses the bot.

### Hold · All idle hours (`release_hold_pool`)

The Burst tab has one executor and a separate replay selector. The header names the
configured live strategy. Selecting Hold previews BTC, ETH, SOL, XRP, BNB and DOGE
on Binance Futures. Selecting HistGB restores its five-market preview. A preview
does not save state. Live verdicts for an inactive strategy are unavailable.
The chart uses completed 1h candles only. Change its replay window between 7, 14
and 30 days or zoom into a shorter period. Forming prices never drive these signals.

Hold sizes hourly breakouts with per-market gradient-boosted trees and a three-seed
neural ensemble trained on the data preceding the 2026 research window. XRP uses
the tree only. These classifiers are frozen. A rolling inventory regression is
refit every 28 days. A weekly regression uses up to 180 days of matured examples
to estimate the value of retaining units in idle hours. There is no RL policy.
The countertrend adjustment can change a small target's direction. A matching
channel or a qualifying hold score can retain existing units beyond the breakout
time limit. Idle permission alone cannot open a position. There is no stop loss.

Entry arrows mark every qualifying completed hour, including repeats. The replay
starts flat and ignores earlier breakouts for new orders. It reprices every five
minutes, delays execution by one five-minute step, charges the selected fee per
side and includes funding. The retention model's training labels use the archived
5 bp per-side assumption. Replay ignores actual lot sizes, spread, partial fills,
account margin and competing bots. Its public candle history, finite warmup and
execution assumptions can produce different results from the archived study.

To replace the live strategy, select the candidate and run its replay, unlock the
terminal and confirm **Replace live with …**. The authenticated toggle checks the
expected previous strategy, a current panel, available markets, account freshness,
one-way mode, working and conditional orders, tracked and exchange positions and
pending submissions. It does not close positions. A successful switch saves the
old settings, arms the replacement and waits for a new completed hour. The usual
save and arm controls cannot switch strategies. Default limits are 3× active
budget, 2.5× per coin, 4.5× gross across the account and 5× exchange leverage.
Pause blocks additions. Reductions continue. Reconcile an interrupted submission
by client order ID before any retry. Edit live Hold rules only when paused and flat.

For deployment, build the feed helper on the target host from the checkout root
with `c++ -O3 -std=c++17 -shared -fPIC backend/burst_hold_curve.cpp -o backend/burst_hold_curve.so`.
The feed uses NumPy and pandas. Create the writable `backend/data/burst_hold`
directory owned by the service user, install both `scripts/burst-hold-feed.*`
units and enable the timer. The job reads public market data only and atomically
publishes the hourly panel. Check its service result and the status fields
`hold_ready` and `hold_bar_s` after an update. Stale inputs block Hold execution.
The prebuilt classifier bundle is tracked. For research reproduction, point
`STUDIES` at the archived studies and run `scripts/export_burst_hold.py` to refit
the classifiers or `scripts/check_burst_hold.py` to check the decision rules
using archived forecasts. Neither script is part of the live trading loop.

If paused Tab 4 has exactly one unmatched entry, the Hold preview offers
**Review Tab 4 & switch to Hold**. Unlock and review the entry separately
from the live strategy confirmation. Cancel either prompt to leave both bots
unchanged. No request to switch is sent until both prompts are accepted.

The server rechecks the same saved entry under both bot locks, matches the
original Binance order and quantity, requires fills that offset it exactly,
and checks a fresh flat position, open orders, conditional orders and account
mode. An enabled Tab 4, pending order, ambiguous history, another owner or
changed record blocks the handover. The original entry keeps its verification
history. The archive sends no closing order and creates no synthetic P&L.
Tab 4 stays paused. A crash between the two state saves leaves Burst paused
until reviewed. The handover never runs on startup, replay, or status reads.

## Real-time RL · paper only

The terminal links to `stream-rl.html`, a standalone, read-only research page.
It has no account, bot configuration, strategy switches or order route. This
is an intentional exception to the deployable strategy and Tabs 2–5 interaction
requirements. The research worker continues when the page closes. A browser
refresh, display interval change or ledger selection never modifies the worker.

The worker receives Binance Spot ETHUSDT top-ten partial snapshots at 100 ms,
individual trades and closed one-second candles in receipt order. Full snapshots
replace both sides. Their update IDs must advance but need not be consecutive.
Depth times are receipt times. Trades use the exchange trade time and buyer-maker
flag. Missing trade IDs, crossed or malformed books and late messages break the
sequence. Allow 250 ms of clock skew on already published events. Require a book
within one second, a trade within 15 seconds and a closed second within 2.5
seconds with six consecutive closes. Discard pending execution and the learning
transition on loss of fresh inputs. Existing simulated ETH remains marked when
fresh data resumes. The page labels snapshots older than five seconds as stale.

The WebSocket reader timestamps frames as they arrive. One model thread consumes
them in order, in batches of up to 32. It evaluates each event separately with
its receipt time. If processing trails receipt by more than one second, the
dashboard reports that the worker is catching up and withholds the live quote
and wallet marks. A complete buffered sequence can still drive the paper
simulation in order, under the original receipt and execution clocks. Never
use later quotes to fill historical orders. Overflow at 512 packets discards
the backlog. A packet waiting over five seconds is dropped. Either event breaks
the sequence and cancels pending execution. The next fresh sequence must warm
up again. Trade and closed-candle
timestamps still have a two-second age limit at receipt. An isolated late event
or trade ID gap resets the sequence on the current socket. Reconnect on transport
failure, invalid stream envelopes or a stalled channel (3 seconds for depth, 4
for closed candles and 60 for trades). Duplicate IDs and stale timestamps do not
extend these deadlines. Retry delays double from one second to a maximum of 30.

The public JSON `feed` field reports process-local reconnects, reset reasons,
discarded queue packets, packets replayed after one second (`buffered`),
latest and maximum queue delays and the latest exchange
trade and candle ages at receipt. Values reset when the worker starts. The older
`gaps` counter also includes skipped execution quotes and spans restarts.
Rolling forecast AUCs are cached in memory until the next scored outcome for
their horizon. A restart rebuilds the ranks from the saved checks.

The online table has 27 states. Each digit encodes negative, zero or positive
as 0, 1 or 2 for bid minus ask ETH across ten levels, three-second signed taker
ETH, and the five-second close change. Both policies start with an illustrative
directional prior of 5, 6 and 2 bp times the respective signs, less 10 bp for
a change of inventory. The frozen copy retains this prior. No return was used
to tune it. Values are estimates, not calibrated forecasts.

Every valid event, including each closed candle, evaluates the cash row before
wallet checks. The larger Q value wins, with ties retaining inventory. Cash-to-ETH
matches go to `entry_signals`, grouped by receipt second with separate counts
for depth, trade and candle events. Chart arrows use those counts alone. Candles
are displayed in complete 1, 5 or 10 second groups with MA7 and MA24. Missing
seconds break the averages. The chart keeps 600 closed seconds. The ledger
keeps the last 30 fills for each account. Totals cover the run.

The first eligible event at least 250 ms after the last sample commits both
hypothetical choices. Each paper wallet starts with 1,000 USDT and can own
0.05 ETH or hold cash. A new snapshot 100–1,000 ms later prices fills by
walking the visible book. The simulator requires sufficient depth and assumes
10 bp fees per side. The next executable midpoint supplies the holding return.
With negligible market impact, both counterfactual inventory paths share
the next book. Q-learning updates all four values from the previous sample
using immediate net basis points and the best next value for the resulting
inventory, with step size 0.04 and discount 0.99 per elapsed second. Neither
simulated wallet trains the table. Report fees, realized P&L, open P&L at
midpoint, and totals separately. Open P&L excludes future fees. Account safety
and actual order routing are outside this simulation.

Run `research/stream_rl/feed.py` with Python 3.12 and aiohttp 3.13.4. Install
`feed.py`, `paper.py`, `comparison.py`, `sequence.py`, `large_moves.py`, the shared library below
and a dedicated `venv` under `/opt/skhynix-rl`. Install
`scripts/skhynix-rl.service` and enable the service. Link only
`/var/www/skhynix/stream-rl.json` to `/run/skhynix-rl/snapshot.json`. Keep the
private checkpoint in `/var/lib/skhynix-rl/state.json`. The service writes it
on fills, every 15 seconds, and on clean shutdown. The model thread serializes the
complete private state and hands it to a single disk writer. When storage is
slow, new fills are included in the next snapshot after that write finishes.
Clean shutdown waits for pending writes and saves the final state. A restart
restores the learners and wallets and waits for fresh data. Replacing this worker only
requires restarting `skhynix-rl`. The trading daemon imports none of its code.
The unit limits this worker to 35% of one CPU and 96 MiB. It can use up to
350 ms of CPU time per second to drain short trade bursts. Nice 4 leaves it
below the trading daemon in scheduling priority. Run `systemctl daemon-reload`
after replacing the unit, before restarting the paper worker.
Use `scripts/deploy_frontend.sh stream-rl.html` for the page.

### Side-by-side forecast and execution trial

The same paper worker now also loads `research/stream_rl/comparison.py`. Install
it beside `paper.py` and `feed.py`. Preserve the private checkpoint when
restarting `skhynix-rl`. Older checkpoints carry forward the original Q table,
wallets, fills and timestamps. The new comparison starts on the first valid
observation and opens four matched paper wallets only after the first valid
60-second label and all shorter horizons have trained. The original lifetime
wallets continue through this warmup.

Each accepted book, trade and completed candle updates the current forecast.
Five separate normalized online linear regressions predict midpoint changes
in basis points over 1, 5, 15, 30 and 60 seconds. The bounded inputs are total
and best-level depth imbalances, three-second signed taker flow relative to
gross flow, compressed net ETH, the most recent signed print within that
window, the five-second closed move relative to midpoint, and its magnitude
times depth tilt. The regressions never read fees, P&L, inventory, execution
preferences or simulated fills.

Save the current feature vector, midpoint and forecasts on the first valid
depth event at least one second after the previous sample. Grade each saved
estimate against the first valid midpoint at or after its horizon. Discard
outcomes more than 500 ms late. Gaps and worker restarts discard unfinished
labels. Use the initial outcome only for training. For subsequent outcomes,
score the stored forecast before the weight update. The gradient uses the
current model on the saved inputs, with step 0.03 divided by one plus squared
input norm. Overlapping labels may train. Each horizon's displayed checks
require a start at or after the previous scored window's actual end.

MAE is mean absolute error in bp over those checks. Zero MAE is the error
of always predicting no change over the identical windows. Skill is
100 × (1 − MAE / Zero MAE) percent and unavailable if the denominator is
zero. Direction accuracy excludes zero calls and flat outcomes. Its denominator
can be much smaller than the number of checks. A high direction hit rate can
coexist with worse absolute errors and unprofitable paper execution. Latest
graded calls may come from overlapping windows. These are prospective online
observations, with no claim of statistical independence.

The separate execution learner uses the five forecast signs and the magnitude
of the 60-second forecast in units of the assumed fee per side, capped at
band two. Its starting values for choosing ETH equal the current 60-second
forecast. Switching subtracts the one-way fee. The learner fits corrections
to these values using the same next executable midpoint, depth costs, fees,
inventory-specific continuation and elapsed-time discount as the original.
The cash row always generates entry signals independently of the wallets.
The two chart selections use their respective `entry_signals` streams. The
interval selector changes display only.

The four comparison wallets start flat with 1,000 USDT each and share the
same sampled decisions and delayed quotes. Original applies the continuing
online policy to its new wallet. Split applies the separate execution policy.
Frozen applies the unchanged initial policy. Buy and hold takes the first
eligible purchase and retains it. The matched results exclude earlier P&L.
Gross P&L adds back fees to net P&L and retains the effects of crossing the
book. The split advantage equals its gross difference plus fees saved against
Original. The lifetime wallets remain separate. The scorecard and action
values are observations of the running paper trial, with no order or strategy
configuration controls.

### GRU and TCN matched trial

Compile the CPU library on the target architecture in a staging directory
containing the five worker modules. Smoke-test the standalone imports before
installing the worker and `native_sequence.so` together. Keep the library
name distinct from the Python module.

```sh
c++ -O3 -std=c++17 -fPIC -shared sequence.cpp -o native_sequence.so
/opt/skhynix-rl/venv/bin/python -B -c 'from feed import SequenceTrial, LargeMoves, library; lib=library(); SequenceTrial(lib, large=LargeMoves(lib))'
```

Both networks see 32 public market events in receipt order. Every eligible
book or individual trade adds one row. Each row has ten bids and ten asks
in best-first order. For each level use tanh of the signed distance from
that event's midpoint in units of two bp and log(1 + ETH size) / 4.
For a trade use the latest already received book. The seven remaining inputs
are receipt interval, midpoint change, trade indicator, print price relative
to midpoint, log(1 + ETH traded), taker sign and print delay. Apply tanh to
time intervals in units of 100 ms and delay in units of 250 ms, and use
the same two-bp scale for price changes. Each individual print is preserved
in the sequence until it rolls out. The time spanned by 32 events varies.
A completed candle evaluates both entry policies on the latest forecasts.

The GRU uses eight recurrent units reset to zero at the start of each
window. The TCN uses five eight-channel causal tanh layers with kernel width
two and dilations 1, 2, 4, 8 and 16. Each encoder has five linear heads.
Train on every timely outcome with the saved sequence, backpropagating
through the full encoder and the corresponding head. Targets for training
are midpoint changes in bp divided by the square root of horizon seconds.
Use unit-threshold Huber loss and stochastic gradient descent with a global
gradient norm cap of one and learning rate 0.005. Report unscaled bp.
Only private checkpoints retain parameters and execution tables. Gaps and
restarts discard partial sequences, ungraded calls and pending decisions.

The new trial keeps the existing learners and wallets running. It opens a
separate set of five cash wallets when all heads have trained and the linear
predictor is ready. From that time, grade all three predictions from the
same saved origin, midpoint and outcome using the preceding disjoint-window
rules. Original produces actions only. Prior 50 and last 50 compare skill
against zero on consecutive blocks of 50 scored outcomes for each horizon.
Missing blocks and zero baseline error have no skill percentage. A higher
update count alone gives no evidence of better predictions.

Each network has its own cost-aware execution learner with the split model's
state, update and fill rules. The continuing original and linear policies
supply decisions to the fresh matched wallets. Buy and hold is a passive
reference. Every wallet shares the same delayed execution book. The new
window has its own per-policy `entry_signals` streams, including evaluations
on every eligible completed candle. Markers use the selected window and
policy. Changing a chart interval, forecast horizon or fill ledger only
changes the view.

### Large moves and automatic trials

The Large moves view displays a parallel ETH/USDT paper experiment. The 60s
and 180s buttons select an evaluation horizon and that horizon's wallets.
They never reconfigure a trading bot. The frame reads the same public
snapshot as the existing experiments. No exchange account is used.

Each new GRU and TCN starts with its own weights and reads the continuing
32-event raw input window. Each duration uses two logits of a three-class
softmax with the neutral logit fixed at zero. Initial probabilities for up,
down and neither are approximately 1%, 1%, 98% at 60s and 5%, 5%, 90% at
180s. These are starting assumptions. Stochastic gradient descent applies
cross-entropy loss with a 0.02 step and unit gradient norm cap through each
network. The original networks keep their weights and midpoint targets.

Save calls and event inputs on a shared sampled decision at least one second
after the previous origin. Use the delayed executable 0.05 ETH depth prices
at that decision and the first executable decision at or after the horizon.
Both legs use the worker's existing 100–1,000 ms fill delay and walk the
visible book. Drop labels whose exit decision is over one second late.
Stale streams, reconnects and restarts discard unfinished labels. Partial
depth never produces a synthetic price.

- Up requires exit bid proceeds after fees to exceed entry ask cost with fees.
- Down requires entry bid proceeds after fees to exceed the cost of buying
  back at the exit ask with fees. No paper account shorts ETH.
- Neither includes break-even outcomes. The assumed fee is 10 bp per side.
  The exact cost depends on depth, spread and both delayed prices.

Score the frozen call before training. Overlapping outcomes can train. A
scored check must start at or after the previous scored exit fill. Report
separate class counts for checks and training, pending calls and dropped
labels. The multiclass Brier score is the mean sum of squared differences
from the one-hot outcome. Skill compares Brier error to the historical
event rate known at issue, smoothed by ten observations at the initial
probabilities. A positive score reduction can come from predicting neutral
outcomes. Also inspect correct directional calls, captured moves and the
fraction of profitable buy calls. Missing denominators display a dash.

Each paper policy compares cash against its predicted net long return using
the class probabilities and conditional average realized round-trip returns
from all timely labels. One initial observation per class anchors up at
break-even, down at minus four one-way fees and neither at minus two fees.
The higher value determines the cash action. The wallets sell on the first
valid shared decision at or after the corresponding duration from the entry
decision, even if the current cash action still prefers ETH. After a gap an
overdue paper exit waits for a valid execution quote. Every eligible raw
event and completed candle supplies a fresh evaluation to each policy's
`entry_signals` stream independently of the wallet and scheduled exits.
Existing GRU, TCN, linear and original policies retain their execution
learners and apply their actions to fresh comparison wallets. Buy and hold
enters once. The ledger labels the horizon for each new wallet explicitly.

Flow is a three-class logistic classifier using depth, signed three-second
trade volume, recent price change, magnitudes and depth-flow interaction.
Auto blend mixes Flow, GRU and TCN. Each horizon starts at equal weights,
then uses normalized exponential weights on cumulative negative log loss
with 0.97 decay, updated only after non-overlapping checks. Its own calls
are graded prospectively. Every 20 disjoint checks the rotating paper
classifier restarts with the next of six alternatives. It cycles through
depth, trade flow, momentum, depth with flow, fast and slow learning. The
last two use the full Flow features with steps 0.08 and 0.005. All other
logistic classifiers use 0.02. The display compares each block with Flow on
the same checks and retains the last six completed blocks per horizon. Old
pending labels cannot train a new block. The rotating wallet continues across
blocks, including outstanding scheduled exits. Neither automation changes the
incumbents, promotes a candidate to live trading, or submits orders.

### Historical pretraining and live comparison

The large-move page compares four fresh paper wallets per horizon. The two
online rows mirror the current GRU and TCN forecasts and cash decisions from
the instant the comparison starts. The other two rows start with pretrained
weights and the training partition's counts and sums for the return estimates.
They keep learning on the same timely labels as the incumbents. All four
see the same events, delayed executable quotes and fees. Each has its own
balance, signals, fill ledger and scheduled exit. The original wallets and
longer running scores remain intact. The shared horizon selector changes
the display only. A snapshot carries the run start, model bundle ID, data
source and issue time. The checkpoint binds the run to that bundle. Loading
a different bundle into the same run is an error.

The Tardis Binance Spot ETHUSDT sample contains one UTC day per month.
Train on December 1, 2025 and January 1 through May 1, 2026 (firsts only).
Select the lowest mean of the two validation Brier scores per network on
June 1. Lock the parameters before scoring July 1, August 1 and September 1.
The held-out comparison uses fixed weights, initial untrained models and a
constant training frequency smoothed with the same ten prior observations.
It never updates on the test days. Each metric pools checks across days.
See `research/stream_rl/evaluation.json` for daily counts, input file digests,
validation scores and the frozen evaluation. A move AUC of 0.5 is chance
ranking for either cost-covering direction versus neither. Direction AUC
ranks up versus down among actual large moves only. A move ranking advantage
alone does not demonstrate profitable timing.

Reproduce with Python 3, NumPy and a C++17 compiler from the checkout root.
Use an empty data directory outside the checkout. The public monthly samples
are described in the [Tardis download guide](https://docs.tardis.dev/downloadable-csv-files/overview).

```sh
work=$(mktemp -d)
for day in 2025-12-01 2026-01-01 2026-02-01 2026-03-01 2026-04-01 2026-05-01 2026-06-01 2026-07-01 2026-08-01 2026-09-01
do
  mkdir -p "$work/$day"
  for kind in book_snapshot_25 trades
  do
    file="$work/$day/$kind.csv.gz"
    curl -fsSL --retry 2 -o "$file" "https://datasets.tardis.dev/v1/binance/$kind/$(echo "$day" | tr - /)/ETHUSDT.csv.gz" || exit 1
    gzip -t "$file" || exit 1
  done
done
c++ -O3 -std=c++17 -shared -fPIC research/stream_rl/sequence.cpp -o "$work/native_sequence.so"
python3 -m research.stream_rl.history "$work"
python3 -m research.stream_rl.pretrain "$work" "$work/native_sequence.so" "$work"
```

Merge by receipt microsecond, depth first on ties. Keep ten levels per side
and signed individual prints. Reuse the live encoder with one previous
event for the first time and price deltas. Store features in float32 and
convert to double for the native library. Sample every ten seconds starting
one minute into each day. Price each leg at the first available book 100 ms
to one second after the decision, sweeping up to ten levels for 0.05 ETH.
Use the same fee-adjusted result function at both durations. The replay
has no closed-candle readiness gate or live network reconnects. It excludes
targets crossing snapshot gaps over one second, trade gaps over 15 seconds,
invalid trade latency or broken trade IDs. This can favor active periods.
Training labels overlap. For each horizon separately, validation and test
require a new decision at or after the previous scored exit fill.

Train both classifiers for three passes with seed 701, shuffling only
training outcomes. Average parameter snapshots every 256 steps during the
second half of each pass. Reproduction can vary across C++ standard libraries
and floating point implementations. The saved weights encode the selected
models directly. Offline buy counts refer to scored decisions. Live wallet
fills include all executable paper decisions and are reported separately.

### Five-horizon ETH spot paper comparison

The five-horizon run has its own ten paper wallets and scores. Both encoders
make simultaneous forecasts for 1, 3, 5, 10 and 15 minutes on each eligible
closed second after raw input warmup. Selecting a row or chart overlay only
changes the view. The earlier large-move experiments retain their original
weights, clocks, entry streams, wallets and stricter continuity requirement.

Use the original frozen pretrained GRU and TCN's eight hidden units on the
latest 32 individual trades or book updates, with one preceding event for
time and price deltas. The frozen encoders are shared across durations within
each architecture. Append summaries of the last 10, 60 and 300 completed
receipt seconds. Each summary includes observed depth coverage, mean final
depth imbalance, signed share of individual print volume, log volume and
print count per observed book second, scaled price change and volatility.
Return calculations skip gaps between adjacent seconds. Show coverage while
history builds. The ten softmax readouts use training-only standardization
and separate regularization selected by September Brier score. Only the
readouts and conditional payoff estimates update during this live trial.

For reproduction, use the same ETHUSDT archive commands above with three
more firsts (October, November and December 2026), the updated native library,
NumPy and SciPy. The nine monthly dates from December 2025 through August
2026 fit the readouts, September selects them, and the later three dates
remain out of both stages. The original encoder training and selection dates
are entirely before these new test dates. Keep caches outside the checkout.

```sh
c++ -O3 -std=c++17 -shared -fPIC research/stream_rl/sequence.cpp -o "$work/native_sequence.so"
python3 -m research.stream_rl.prepare_horizons "$work" "$work/native_sequence.so" "$work/cache"
python3 -m research.stream_rl.fit_horizons "$work/cache" "$work"
```

Use the locked `five_models.json` with its matching `pretrained.json`.
The full evaluation includes daily results, continuous-only results, source
hashes and validation candidates in `five_evaluation.json`. Offline entries
use the first executable book after the same delay at a ten-second grid.
Evaluation skips overlapping checks per horizon and keeps parameters fixed.
The event rate is a constant training-only baseline for each horizon.
Direction AUC ranks up against down only among realized qualifying moves.
Movement AUC ranks either direction against neither. Inspect both alongside
directional hits, buy decisions and wallet P&L.

Each live forecast estimates long return after costs using the three class
probabilities and conditional mean net returns. Positive expected return
produces an entry signal independently of inventory or balance. Each horizon
and architecture has its own 1,000 USDT wallet and signal stream. A buy
requires cash, one free position slot and a fresh executable quote. Both
legs walk ten levels for 0.05 ETH with a 10 bp fee per side. Close on the
first valid quote at least 100 ms after the scheduled horizon, even after
an interruption. Record actual delayed wallet exits independently of scores.

Issue labels on a successful delayed entry quote at least ten seconds after
the previous issued origin, including when no strategy trades. Each endpoint
requires a valid book 100 to 1,000 ms after its target time. The new trial
grades point-to-point returns using both endpoints. An intervening feed pause
invalidates unfilled entries and the raw event sequence, marks the label as
interrupted and excludes it from the continuous subset. Never interpolate a
missing price. Drop stale or missing endpoints and pending labels at process
restart. Score disjoint checks using probabilities frozen at issue before
learning on every valid label. Display interruptions, ungraded calls and
late drops separately. Unavailable scores and stale account marks stay
unavailable. No authenticated account, futures, margin or exchange orders
are involved.

### Two-stage ETH spot comparison

The paired experiment shares the five-horizon decision, raw features, frozen
encoders and training-only input scaling. Each horizon and network has two
binary logistic layers. Every valid endpoint trains the move probability.
Only a realized move that clears costs trains the probability of up given a
move. A move with low predicted probability still trains direction. Multiply
these probabilities to get the unconditional up probability. Down uses the
complementary conditional probability. Neither is one minus move probability.

Run the offline fit with the existing five-horizon cache and model package.

```sh
python3 -m research.stream_rl.fit_stages "$work/cache" "$work"
```

Use separate September validation Brier scores for the two layers. Save the
fit before reading the three later days and verify the frozen three-class
models reproduce their original scores. The package records the parent model
ID. Keep the locked fit and caches outside the checkout. The evaluation file
records selection, daily results and uninterrupted checks.

The current online three-class forecasts are copied at issue into the new
comparison with their own fresh shadow wallets. Each pair shares the same
conditional net payoffs, quote timing and long-only execution policy. The
twenty new wallets are independent of the ten running wallets. Each has its
own signal stream, positions and outcomes. The separate paper page reports
fixed experiments with no live bot configuration or exchange orders.

Report probability of a move and conditional direction separately. The move
score uses every disjoint check. Direction uses only realized moves, including
those for which neither was the most probable class. Ties receive half credit.
Brier error and hits accumulate since the paired start. AUC uses the most
recent 100 disjoint checks per horizon and is unavailable until both relevant
classes occur in that window. Mark interruptions, late drops and pending
observations separately. Never substitute zero for an unobserved score.

### Learning versus frozen encoders

The encoder comparison copies the running joint and two-stage GRU and TCN
predictions as frozen-encoder controls. Each adaptive model starts from the
same encoder parameters and a private copy of the current prediction layers.
Both sides continue to learn in their prediction layers. Each of the four
adaptive encoders shares its representation across the five horizons. No
encoder writes into another model. Forty new simulated wallets start together
with the existing quote delay, cost, signal and execution rules. The earlier
experiments retain their wallets and scores.

Store one 32-event tensor and the original market summaries per issued
timestamp, shared across horizons. Score the saved forecast first. When
a valid endpoint arrives, recompute the training gradients on those original
inputs at current parameters. Differentiate through the clipped input scaling
and all GRU gates or TCN layers. For the joint model use three-class cross
entropy. For two-stage training use binary cross entropy on movement, adding
the conditional direction loss only for a realized cost-covering move. A
quiet outcome can change the shared encoder even though the direction layer
receives no direct update. Keep the prediction-layer learning rule identical
to the control. Cap the L2 norm of each encoder step at 0.0005. Show cumulative
step counts and L2 distance from the starting encoder, separately from
forecast quality. Persist all weights and counters in the private checkpoint.

For offline evaluation, build the current native library and use the existing
five-horizon cache and raw input archives. Each test date starts with the
original pretrained weights. Replay in receipt order on the ten-second grid,
learning only after the appropriate delayed endpoints and scoring disjoint
windows. The replay checks its original quote and class alignment. Its
execution opportunities are restricted to the sampled grid. Report signal
counts separately from simulated fills, realized P&L and open positions.

```sh
python3 -m research.stream_rl.replay_encoders "$work" "$work/cache" "$work/native_sequence.so" "$work/encoder-replay.json"
```

## Kimchi Squeeze paper portfolios

Four pairs, Broad basket, Relative rotation and Basket + rotation use the same spot and hedge
scans with independent $500 spot and $500 hedge wallets. The comparison is
paper-only. The scanner reads wallet metadata and withdrawal terms. It must never
place orders or send funds. Starting a new comparison requires terminal
authentication and replaces all six histories. Upgrading an
older checkpoint starts only the missing portfolios on the next scan. Preserve
the standalone tracker, earlier trades, active spikes and earlier comparisons.

Use one exchange-time cutoff per scan for all six methods, the standalone
tracker and premium history. Read Upbit, Binance spot and perpetual depth,
Lighter and both currency conversions from continuous public subscriptions.
Match Binance spot depth to the timestamped update with the same symbol and
update ID. Bulk Binance depth updates every 1 s on spot and 500 ms on
futures when books change. BTC and spot USDC use 100 ms updates.
Include in-flight events through the cutoff and exclude later
events. Never fetch replacement depth after ranking a signal. Missing depth
blocks the affected fill or mark. Inventory can mark an Upbit/perp pair
without a Binance spot quote. Transfers require all their legs.

Allow 350 ms for in-flight packets. All four streams must progress through
the cutoff within one second. Reset on disconnect and wait for at least 85%
book coverage per feed before resuming. Collect public depth in a dedicated
worker. A failed cut can be retried up to three times, each from scratch.
After that, report the missed scan and retry in five seconds. Preserve normal
backoff for HTTP errors. These are feed integrity checks.
An unchanged book on a healthy stream keeps its last change time, with
maximum ages of 300 s on Upbit, 180 s on Binance spot, 90 s on Binance
Futures and 30 s on Lighter. Show the shared cutoff in KST, buffer duration
and venue coverage. Expose source times for auditing. Never apply funding
against a stale transfer cover or present a stale liquidation value as fresh.
Keep prior fills and original timestamps intact across upgrades.

Use the same six comparison ledgers in the Inventory Carry portfolio tracker.
Selecting a method changes only the local view. Show its start and scan times,
spot and hedge balances, equity before closing fees, net P&L if closed, positions,
exits and entry checks. Link each comparison heading to its matching tracker and
each tracker to its own rules in the shared comparison editor. Keep the original
standalone tracker with $1,000 reference quotes separate. Its save and reset
controls apply only to that account pair. Never fall back to the original
balances when comparison data is unavailable.

Show lifetime metrics with their own start times. For the common chart subtract
each existing book's net liquidation P&L on the first jointly priced scan. A book
that starts on that scan uses its pre-fill zero, so entry costs appear immediately.
If any held quote is stale, withhold the comparison until all books are priced.

Rotation uses the median of eligible coin premium midpoints for a $125 ticket.
Add the prior EMA of the coin's deviation from that median, initialized at zero
and reset on a change of quote source or after 24 hours without a quote. Subtract
the buy premium to get the discount. Rank qualified coins by discount less estimated
round-trip fees. Every scan publishes all matches before wallet and slot checks.

After regular exits, a full rotation book can switch one pair per scan. Reprice
the outgoing quantity and the incoming funded size on both books before closing.
The switch estimate in percentage points is the old sell premium less the new buy
premium, adjusted for their baseline difference, both pairs' switching fees and
any adverse funding difference over the configured hours. Only executed paper
fills, fees and settled funding enter P&L. A switch can realize a loss.

Basket + rotation inherits the broad basket settings and the relative rotation
switch settings at launch. Its opening basket and independent entry signals use
the usual spike-weighted tickets, scaled to both wallets. The discount condition
applies only to replacement candidates. Track a separate EMA of premium offsets
at the basket ticket sizes. If the wallets cannot fund every new target, compare
sales of existing pairs against eligible unheld coins, using the same cost and
funding adjustments as Rotation. Switch at most one pair per scan. Keep the
basket minimum fill and cash limits for the replacement, then allocate remaining
cash across ordinary entries. Show the difference in same-period net liquidation
P&L. An incumbent basket can have different starting positions and sunk costs.

The 24-hour premium archive uses $1,000 reference quotes. The API keeps the
original sell points and provides a parallel `buys` array of [hedge, spot] values
at the same scan times. Missing sides and scans before the upgrade remain null.
These snapshots do not reconstruct full depth or the portfolio's actual fills.


### Lighter inventory hedges

The standalone tracker and the four inventory methods share a sequence-checked
Lighter perpetual book per listed coin. Short at bids and cover at asks. Sweep
the held quantity for marks and the funded quantity for fills. Keep standalone
Upbit reference pricing. Convert USDC prices at Binance spot USDC/USDT midpoint.
Value changes in the short in USDC before converting the difference to USDT.

Use the Lighter row of the public funding feed, matched on symbol and market ID.
The rule thresholds and rotation cost comparisons use an eight-hour equivalent.
Credit or debit the short using the hourly settlement value per coin from
Lighter's funding history. Convert at the scan midpoint when posted. Save the
next unpaid hour with the ledger, retry gaps in order and withhold affected
marks and exits while a settlement is missing. Never price Lighter inventory
with Binance spot or perpetual quotes if the native feed fails.

Keep the original archive source codes and label earlier proxy trades.
On the first valid native scan, lock the old short's P&L at its saved cover,
retain prior funding, and start the same quantity at native bids. Retain the
spot leg, original entry premium, margin and start time. Label migrated lots
and reset their quote-dependent rotation baseline. Binance inventory shorts
and both Binance transfer methods retain their own pricing and funding models.

### Transfer loop

The fifth paper ledger starts with $400 Upbit spot cash, $100 Binance spot cash
and $500 Binance futures collateral. At most eight $48 lots on Upbit and two on
Binance are matched by equal coin quantities short from the stocking scan onward.
Stock by previous completed spikes on Upbit and low network cost on Binance.
Apply adjustable initial funding and basis checks. Keep the four-way comparison
window and start the new five-way window at the first jointly priced scan.

On every scan, evaluate ordered pairs of different coins before inspecting
holdings. Sell the low-premium coin on Binance and the high-premium coin on
Upbit. Simultaneously buy replacements on the opposite venues, including extra
units for both withdrawal fees. Binance proceeds net of fees must fund the
Binance purchase including fees. The difference in local cash, in USDT terms,
is the net cycle amount. A signal is a quoted route, a fill is one dispatch,
and a closed trade is one delivered cycle. Display these counts separately.
Stocked routes are a subset limited by available quantities. Show both lists.

Use the larger of the configured delay and network estimate per leg. Release
each lot on a scan with the matching working route after its due time. Never
reduce its short while units are travelling. Credit realized cycle profit once
both arrive. Pending equity is indicative at destination bids. Withhold the
liquidation ranking while in transit or missing marks. Track stocking, exit
fees, basis drift, and estimated funding at announced times separately from
cycle profit. The 35% margin stop halts dispatch and waits for safe paired
unwinds. Preserve pending transfers and funding across restarts.


### All-in sequential transfer

Start the sixth paper portfolio with $500 Upbit spot cash and $500 Binance
perpetual collateral. Do not pre-position any coins or spend another portfolio's
cash. Each scan independently ranks eligible coins for both directions using a
$500 reference ticket. The outbound signal minimizes the Upbit ask over Binance
spot bid premium. The return signal maximizes the Upbit bid over Binance spot
ask premium. Use executable sizes and verified routes. Refresh additional
Upbit withdrawal terms starting with the lowest prospective quotes. Show the
eligible counts because coverage depends on metadata availability and depth.
Both directional premium limits default off. A projected loss can still trigger
a leg. Fees affect sizing, net estimates and settlement.

Only one shipment can be open. Spend the source cash that can be hedged with
the available 1× collateral. Open a short for exactly the delivered quantity
after the withdrawal fee. Leave unused balances on their respective venues.
A leg waits for both its minimum delay and the network estimate. Confirm the
receiving network is working. Sell and cover at current executable prices on
arrival. Keep the short while awaiting marks. The next leg uses that scan's
rankings. Do not reserve a return coin or a price on the outgoing scan. Keep
each leg's fees, signed funding and actual delayed result. A round trip closes
only on return to Upbit. The 35% margin stop prevents further dispatches.

The six-way chart uses changes in net marked equity at the first common scan.
Estimate in-transit units at destination bids after cover and exit fees and
label results as provisional. Never report those estimates as realized or
immediately liquidatable. Retain the earlier five-way liquidation window
separately. Do not reset or rebase the five running histories on migration.
