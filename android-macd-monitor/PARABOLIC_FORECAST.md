# Parabolic Taylor forecast

Open **Predict · Parabolic Taylor** on the dashboard to see the next-candle
MACD state for 1D, 4H, 1H, 15m and 5m.

The calculation follows the Multi-Span matrix's second-order Taylor basis:

    predicted change = latest change + 0.5 * (latest change - previous change)
    predicted value = latest completed value + predicted change

Signal (S) and histogram (H) are projected separately. The predicted 8-state
classification uses the signs of predicted S, H and histogram change (ΔH).
Native double precision is retained; displayed values use four decimals.

The source is the most recent completed candle available at fetch time. The
forming candle's indicator values are excluded. Each row shows source and
target close times in KST, and the panel identifies the market-data source and
fetch time. Missing history produces an unavailable message rather than zeros.

These are provisional next-candle estimates, not confirmed signals. Existing
alignment notifications, causal history and playbook decisions retain their
actual-candle basis. No trading or order execution is added.
