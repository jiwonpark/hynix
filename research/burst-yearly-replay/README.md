# Burst yearly replay

[Year-by-year growth](http://127.0.0.1:60191/archive#tblSum) combines the later Burst replay and the original 12 five-fold tests. Choose a year to fit its chart. The chart shows one coin with the **portfolio** equity and drawdown. The selected period strip gives starting equity, ending equity and return. The comparison, fees, coin statistics and ledger below it refer to the full underlying test window. Pan and zoom as usual, or use **Fit year** to reset the view.

[Window comparison](http://127.0.0.1:60191/windows) retains the 700, 335 and 360 day ranking. [Original CV table](http://127.0.0.1:60191/cv#tblSum) retains the historical sensitivity columns, trade-by-trade chart and fixed-base comparison. The original CV rows in the combined view link to that chart. The existing paper viewer remains at /replay.

## Interpretation

- The forward catalog includes 255 qualifying strategies and one HistGB **historical proxy**. Signals include fixed rules, supervised tree and neural sizing, and in some cases offline reinforcement learning for exits. The chart describes the selected strategy and its model. All periods have been used for research and selection.
- There is no simulated 2022 account for those rows. The original 12 strategies use cross-validation with later training years for 2022–25. Their results appear only with the default settings. Both groups include costs, with different execution and drawdown assumptions. Use the group filter for comparisons within a method.
- The headings follow the original research periods. They are not all full calendar years. The first two forward columns share one account that carries open trades across the boundary. Other windows each start at 1,000 USDT. CAGR uses compounded returns over the tested days only. Worst drawdown is measured within each underlying test and the most negative value is shown. Calmar uses this worst drawdown.

| Heading | KST start | KST end | Days |
| --- | --- | --- | ---: |
| 2023 | 2023-01-01 09:00 | 2024-01-01 09:00 | 365 |
| 2024 | 2024-01-01 09:00 | 2024-12-01 09:00 | 335 |
| 2025 | 2025-01-13 21:25 | 2025-12-14 21:25 | 335 |
| 2026 | 2025-12-14 21:25 | 2026-12-09 21:25 | 360 |

## Local deployment

Run the following commands from this directory. Set `STUDIES` to the offline research directory containing `burst-view.py`, `burst-histgb-full-replay.html`, `swing-launch-concentration` and its linked studies. The frozen research inputs, shared libraries and archived replay code remain local. Use the same Python environment as the original `swing-launch-concentration/open.sh`, plus Node for tests.

```bash
python3 -B test_yearly.py "$STUDIES"
python3 -Bu serve.py "$STUDIES"
```

The viewer binds only to 127.0.0.1. It replaces the older local archive process on port 60191. Use `--port` to run elsewhere. Startup imports and checks the linked studies. No production terminal, bot configuration or exchange deployment is involved.

The checked-in `marks.json` contains one boundary equity per strategy and execution case, keyed by the frozen catalog checksum and rule. To rebuild it run `python3 -Bu build.py "$STUDIES"`. The existing account engine rechecks the original net return and its period returns. The first forward result is the boundary equity divided by initial equity minus one. The second is final equity divided by boundary equity minus one. The browser verifies the selected year against its replay equity. The 335 and 360 day results come directly from the same catalog. Tests exercise all six scenarios and both table sources.
