# 5-Fold Purged Cross-Validation Study (All 5 Years Scored, No XRP)

**Date:** 2026-12-18  
**Scope:** Strictly offline crypto perpetuals research (`BTC`, `ETH`, `SOL`, `BNB`, `DOGE`; `XRP` excluded from the 5-coin basket). No live credentials, no deployment, no live orders.

## Why This Study Exists

In the prior expanding walk-forward study (`research/swing-5coin-mlp-2026-12-18/`), **2022** was reserved purely as initial training data for machine-learning (ML) rows, leaving `train` blanks in the 2022 column. This study answers: *"Don't use only one year for training data — mix it up so every year is scored."*

## Validation Protocol (5-Fold Purged Leave-One-Year-Out CV)

Each of the 5 calendar windows (`2022, 2023, 2024, 2025, 2026`) takes a turn being completely held out for testing while the model trains on the **other 4 years**:

| Held-Out Test Year | Training Years | Purge Gap (Each Boundary) | Strictly Forward-in-Time? |
| :--- | :--- | :--- | :--- |
| **2022** | 2023 + 2024 + 2025 + 2026 | 7 days (right side) | No (sees later years) |
| **2023** | 2022 + 2024 + 2025 + 2026 | 7 days (both sides) | No (sees later years) |
| **2024** | 2022 + 2023 + 2025 + 2026 | 7 days (both sides) | No (sees later years) |
| **2025** | 2022 + 2023 + 2024 + 2026 | 7 days (both sides) | No (sees 2026) |
| **2026** | 2022 + 2023 + 2024 + 2025 | 7 days (left side) | **Yes** (same as walk-forward) |

- **Why a 7-day purge gap (not random candle shuffling)?** Individual 1h candles and 48h outcome labels overlap heavily. Randomly shuffling hours leaks the answer from adjacent candles. Leaving a full year out plus dropping 7 days (`10,080` minutes) around every boundary prevents any candle, warmup window, or 48h label from crossing between training and testing.
- **Honest caveat:** Because 2022–2025 folds include later years in training, 5-fold CV is great for a fair, apples-to-apples comparison across all 5 market regimes (zero `train` blanks), **not** a strictly real-time historical simulation for 2022–2025. Only **2026** is strictly forward-in-time.
- **Window lengths:** `2022` (`oos22`) = 365d, `2023` = 365d, `2024` = 335d (`older` = 700d), `2025` (`middle`) = 335d, `2026` (`recent`) = 360d (total `1,760` days = `4.82` years).
- **Features & models:** Reuses the 55-feature surge/purge dataset (`research/swing-surge-nn-2026-12-18/build_features.py`) and three classifiers from `train_nn_wf.py`: Logistic Regression (`LR`), Histogram Gradient Boosting (`GB` / `HistGB`), and a 3-seed Neural Network (`MLP`, `(64, 32)`). Temporary `dataset.npz` is regenerated only if needed and automatically deleted after caching `oof_5fold_cv.npz`.

## Out-of-Fold Classification Accuracy (ROC AUC, 5 Coins, No XRP)

### 1. 48-Hour Direction Label (`r48`, `N = 20,065`)

| Year | Samples (`N`) | Pooled-5 `LR` | Pooled-5 `MLP` | 1-per-Coin `MLP` | 1-per-Coin `GB` |
| :--- | ---: | ---: | ---: | ---: | ---: |
| 2022 | 4,092 | 0.5056 | 0.5042 | 0.5087 | **0.5131** |
| 2023 | 3,998 | 0.5098 | 0.5141 | 0.5306 | **0.5561** |
| 2024 | 3,738 | **0.5223** | 0.5021 | 0.5169 | 0.5104 |
| 2025 | 3,797 | 0.5262 | 0.5328 | **0.5369** | 0.5292 |
| 2026 | 4,440 | 0.5279 | 0.5000 | 0.5394 | **0.5446** |
| **ALL 5Y** | **20,065** | **0.5085** | **0.5045** | **0.5208** | **0.5261** |

### 2. Triple-Barrier `+6% / -4%` Label (`tb`, `N = 11,307`)

| Year | Samples (`N`) | Pooled-5 `LR` | Pooled-5 `MLP` |
| :--- | ---: | ---: | ---: |
| 2022 | 2,861 | **0.5649** | 0.5536 |
| 2023 | 1,897 | 0.5999 | **0.6086** |
| 2024 | 2,178 | **0.5663** | 0.5611 |
| 2025 | 2,245 | **0.5865** | 0.5650 |
| 2026 | 2,126 | **0.5936** | 0.5523 |
| **ALL 5Y** | **11,307** | **0.5763** | **0.5622** |

## All 12 Strategies — Full 5-Year Performance (`5 bp/side`, `0` Forced Trims, `0` Train Blanks)

From `replay_summary.csv`, sorted by 5-year Calmar ratio at `5 bp/side` (base fee):

| # | Strategy | Type | 2022 | 2023 | 2024 | 2025 | 2026 | 5-Yr CAGR | Worst DD | Calmar | Peak Lev | BE Fee (bp) |
| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `hyb_5w_noX_12x` *(default)* | Zero-ML 5-way blend (no XRP, 1.2×) | +80.5% | +283.4% | +136.4% | +95.6% | +170.2% | **+152.2%** | **-22.7%** | **6.71** | 2.34× | 53.1 |
| 2 | `tp8_ofi_noXRP` | Zero-ML burst + BTC order flow (no XRP) | +125.8% | +510.5% | +266.1% | +367.9% | +166.4% | **+280.5%** | -41.8% | **6.71** | 3.62× | 47.9 |
| 3 | `hyb_5w_ofi_noX_12x` | Zero-ML 5-way + BTC order flow (1.2×) | +80.5% | +301.2% | +165.0% | +123.2% | +169.9% | +167.8% | -25.2% | 6.67 | 2.54× | 52.2 |
| 4 | `sz_r48_gb_percoin_cv` | **#1 ML:** 1-per-coin `HistGB` (`r48`) | +88.0% | +613.9% | +168.3% | +203.0% | +156.9% | **+221.8%** | -38.2% | **5.81** | 3.32× | **59.2** |
| 5 | `sz_r48_mix_doge_cv` | **#2 ML:** Pool-4 `LR` + `DOGE` `HistGB` (`r48`) | +76.1% | +339.1% | +199.1% | +185.7% | +154.2% | +189.4% | -37.0% | 5.11 | 2.92× | 55.5 |
| 6 | `hyb_5w_mlp_cv` | 5-way blend + 1-per-coin `MLP` (1.2×) | +50.4% | +231.3% | +105.7% | +88.8% | +171.5% | +127.4% | -26.6% | 4.79 | 2.50× | 53.5 |
| 7 | `sz_r48_mlp_percoin_cv` | 1-per-coin `MLP` neural net (`r48`) | +44.3% | +335.9% | +164.5% | +203.6% | +173.7% | +177.9% | -38.3% | 4.65 | 3.17× | 51.7 |
| 8 | `sz_tb_mix_doge_cv` | Pool-4 `LR` + `DOGE` `LR` (`tb`) | +66.7% | +314.3% | +163.3% | +191.4% | +191.2% | +184.3% | -40.5% | 4.56 | 3.44× | 51.5 |
| 9 | `sz_tb_lr_pool5_cv` | Pooled-5 `LR` (`tb`) | +78.8% | +266.9% | +158.1% | +193.8% | +156.1% | +173.3% | -38.2% | 4.54 | 3.48× | 50.5 |
| 10 | `sz_r48_lr_pool5_cv` | Pooled-5 `LR` (`r48`) | +74.6% | +304.9% | +157.3% | +181.6% | +138.3% | +170.9% | -37.9% | 4.50 | 3.08× | 50.2 |
| 11 | `sz_r48_mlp_pool5_cv` | Pooled-5 `MLP` neural net (`r48`) | +42.7% | +271.9% | +114.3% | +210.2% | +123.2% | +147.4% | -40.5% | 3.64 | 3.39× | 41.4 |
| 12 | `kelly_p20` | 6-coin baseline reference | +43.6% | +86.2% | +30.1% | +47.5% | +322.1% | +89.2% | -28.6% | 3.12 | 3.81× | 58.7 |

## Key Takeaways

1. **Every single strategy is 5/5 positive across all 5 years**, including the 2022 bear market (`+42.7%` to `+125.8%`), with zero `train` blanks and zero forced deleveraging trims.
2. **Simple zero-ML rules still win overall** once 2022 is counted equally: `hyb_5w_noX_12x` (`+152.2%/yr`, `-22.7%` DD) and `tp8_ofi_noXRP` (`+280.5%/yr`, `-41.8%` DD) tie at **Calmar `6.71`**.
3. **1-per-coin `HistGB` (`sz_r48_gb_percoin_cv`) is the clear #1 ML model** at **+221.8%/yr**, **Calmar `5.81`**, and the **highest break-even fee (`59.2 bp`)** of all 12 strategies (`2023 +613.9%`).
4. **Separate-`DOGE` hybrid works cleanly:** `sz_r48_mix_doge_cv` (Pooled-4 `LR` on `BTC/ETH/SOL/BNB` + dedicated `DOGE` `HistGB`) is the #2 ML model (`+189.4%/yr`, **Calmar `5.11`**, lowest ML peak leverage `2.92×`), beating both Pooled-5 `LR` (`4.50`) and 1-per-coin `MLP` (`4.65`).
5. **Per-coin beats pooled for `r48` neural nets:** `sz_r48_mlp_percoin_cv` (`Calmar 4.65`, `+177.9%/yr`) clearly beats `sz_r48_mlp_pool5_cv` (`Calmar 3.64`, `+147.4%/yr`).

## Interactive Replay & Files

- `replay.html` (`7.7 MB`, self-contained): Numbered (`#1–#12`) clickable/sortable strategy table, clickable `2022–2026` year cells with full 5-year 1h candles and trade legs, year-synced KPI cards, within-year compounding vs. fixed `1,000 USDT` base chart, PnL triangles, 5 zero-warmup MAs, ZigZag(2%) oracle, cursor-anchored gridlines, and drawdown anatomy.
- `replay_summary.csv`: Machine-readable 12-strategy summary metrics.
- `oof_5fold_cv.npz`: Cached out-of-fold probability arrays for all 5 folds.
- `build_all.py`: End-to-end generator (CV training + 5-year simulation + replay packing).
- `replay_template.html`: Template snapshot copied during build.
- `manifest.sha256`: SHA-256 integrity checksums for all committed files.
