# Crypto strategy research handoff

**Status on 17 December 2026 — no validated strategy has met the target.** The work covers fixed trading rules, statistical estimates, supervised models, reinforcement learning (RL), neural networks (NNs) and retrospective bounds. The two ETH replays use fixed rules without RL or NNs. The six-market crossover study also uses fixed rules. All accounts in this directory are simulations.

Start with the [trial log](TRIALS.md), the [directory index](CATALOG.md) and the [early research journal](snapshot/chronicle.md). The journal describes the state at its original dates. The inventory records what was recoverable at handoff, including work predating the move to swing strategies. No live service, account configuration or order is involved.

## Open the replays

Download or check out the repository and open the HTML files in a current browser with gzip decompression support. They contain the historical data and work offline.

| Replay | What to inspect | Files |
|---|---|---|
| [ETH moving averages](snapshot/studies/swing-ma-crosses/trades.html) | Starts on hourly candles. Select a pair to see only its trades. Change the feed, timeframe, window or execution mode. | [Rules and results](snapshot/studies/swing-ma-crosses/README.md) · [Source](snapshot/studies/swing-ma-crosses/view.in) · [All 560 accounts](snapshot/studies/swing-ma-crosses/pairs.csv) · [Monthly and block results](snapshot/studies/swing-ma-crosses/pair-periods.csv) |
| [ETH MACD scale-in and exits](snapshot/studies/swing-macd-day-exit/trades.html) | Compare hourly, four-hour, daily and vote-count exits. Inspect equity, price, position, fills and P&L triangles together. | [Rules](snapshot/studies/swing-macd-day-exit/README.md) · [Source](snapshot/studies/swing-macd-day-exit/view.in) · [Exit comparisons](snapshot/studies/swing-macd-day-exit/exit_accounts.csv) |
| Monthly research calendar | After restoration, open `studies/swing-monthly/monthly.html` to filter 12,976 settings. The calendar and both monthly CSV exports are included. Some links to older chart pages require the external study tree. | [Calendar archive](snapshot/history/calendar.zip) · [Look up a setting by ID](handoff.py) |
| Six perpetuals | [Moving-average portfolio](snapshot/studies/swing-cross-portfolio/README.md) and [joint drawdown bound](snapshot/studies/swing-drawdown-cost/README.md) | [All portfolio periods](snapshot/studies/swing-cross-portfolio/periods.csv.gz) · [Bound certificates](snapshot/studies/swing-drawdown-cost/results.csv) |

## Reproduce from a fresh checkout

Run these commands from `research/crypto`. The reader uses only Python's standard library. The chart rebuild additionally calls Node for JavaScript syntax validation. The original environment used Python 3.9.6 and Node 23.11.0.

```sh
python3 -B handoff.py verify
python3 -B handoff.py calendar S1167
python3 -B handoff.py find swing-ma-crosses
python3 -B handoff.py replay
python3 -B handoff.py restore /tmp/crypto-research-copy
```

* **verify** checks the [release hashes](SHA256SUMS), every included file and archive member, both monthly matrix exports, the individual ETH ledgers and the six-market period arithmetic. It does not re-fit old models.
* **calendar** prints the chosen setting with its original rule, budget, cost scenario and 49 calendar segments plus 46 complete blocks, as CSV. Six calendar segments are partial. Use the complete flag when scoring.
* **replay** reconstructs the bundled input from the ETH moving-average chart in temporary storage. It recomputes the crosses, accounts and period returns, regenerates the HTML and compares the results with the original manifest. It leaves the checkout unchanged. Stored browser evidence and separate latency tests are checked as artifacts. They are not rerun by this command.
* **restore** requires a new destination. It reconstructs the original directory layout for the included files, including the chart's `inputs.gz`. It executes no historical programs. Work on a copy of the restored directory. Some historical scripts overwrite their output, and some data collectors access the network.
* **find** searches the [inventory](snapshot/inventory.csv.gz). Each row records the original path relative to its source root, length, source SHA-256, storage location and included SHA-256. A row marked `external` has no payload in Git. An `embedded` row is reconstructed from the chart.

The optional command below checks 27 recorded gain bounds and 2,000 tiny inventory problems after restoration. It needs NumPy, SciPy and a C++17 compiler named `clang++`. The original analytical environment used NumPy 1.26.4, pandas 2.2.1 and SciPy 1.13.0.

```sh
bash /tmp/crypto-research-copy/studies/swing-drawdown-cost/run.sh verify
```

## What was preserved

The snapshot contains **6,562 files or embedded payloads**, including 3,102 source and template files, 703 Markdown files and 2,339 CSV or compressed CSV tables. Counts include alternate versions. They do not represent independent trials. [build_snapshot.py](build_snapshot.py) defines the selection rules, and [catalog.py](catalog.py) builds the index. The indexed working trees contain 47,328 entries including 40,766 external files.

| Location after restoration | Contents |
|---|---|
| `studies/` | Later studies, original plans, source, models' evaluation code, checks, compact results and selected complete replays. Start with `swing-monthly`, `swing-ma-crosses`, `swing-cross-portfolio` or `swing-macd-day-exit`. |
| `workspace/` | Early work, data preparation and evaluation. Its main working directory is `transitions/pivots/capture/predictors/research`. The early journal's short paths refer there. Machine-specific export paths in 16 workspace files were normalized. |
| `legacy/` | The non-ZIP members of the earlier research source archive, grouped in 42 preserved studies. These include superseded versions. The nested raw market archives remain in the original outer archive. |

**Storage boundary.** The full research trees span several gigabytes. Large minute and order-flow caches, many per-fill ledgers, trained arrays, machine-specific libraries and most older generated HTML files remain external. Some older outputs had already been removed during cleanups. Their absence is not evidence of a failed trade or a zero result. Project-wide historical manifests can reference files absent from this snapshot. The snapshot's own verification is independent of them.

On the original machine, look for the workspace root named `macd-spans-20261214.*` in the system temporary directory. The study root is the thread visualization directory containing `swing-ma-crosses` and `research-sources.zip`. Temporary storage may expire. Preserve the original directories before relying on them for another full run. To check a candidate root without altering it, run `python3 -B handoff.py external workspace /path/to/workspace-root` or `python3 -B handoff.py external studies /path/to/study-root`. A fresh checkout alone cannot regenerate every historical result.

For full replays with those data, set `RESEARCH_ROOT` to the working directory ending in `predictors/research`. Check the relevant study's `run.sh` for its path order and dependencies. Use the original verified checkout of the data or a separate restored copy with the required dependencies, compiled libraries and manifests supplied. Preserve file layout. Many studies import different modules with the same short names. Running one from the wrong directory can change its inputs.

## Next agent

1. Read [the evaluation contract and open work](TRIALS.md) before choosing another rule. Preserve the negative results and distinguish simulated performance, relaxed bounds and raw signals.
2. Reproduce the ETH control and inspect the three full portfolio histories before changing the signal. The hourly single-pair ETH chart and the four-hour six-market allocation study are different experiments.
3. Record the experiment design before examining results. Give every trial a unique ID, source version, input checksums, time window, sizing, cost settings and execution rules. Preserve all attempts, including controls and failures.
4. Use a new study directory. Leave the frozen handoff intact. No order credentials, production connection or deployment are needed for any check described here.
