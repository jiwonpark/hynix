# Exit-When-Surge-Dies Study vs. 48-Hour Timer (Zero ML · Blind 2022 OOS)

Offline crypto perpetuals research (`BTC, ETH, SOL, XRP, BNB, DOGE`). No live credentials, no production deployment, no orders.

## Question
Instead of holding our Short-Burst entries (`rb_b4rm_48h_kel`) up to a fixed **48-hour** deadline, does exiting early when the surge looks like it died (volume drying up, fast moving-average break, reversal/engulfing candle, momentum flip, stalled high/low, volatility shrinking, or 30-day direction flip) beat the 48-hour timer?

## Answer: **No — 0 out of 39 signal-based exit rules beat the 48-hour timer.**
- On `2023–2026` (`exit_scan.py` → `exit_scan_2023_2026.csv`), **0/39** beat plain `base_48h` (`+199.9%/yr`, `Calmar 4.79`) or `tp_8p_1m` (`+265.1%/yr`, `Calmar 6.39`), and **38/39** had a *worse* worst-case drawdown.
- On the 5-year true-warmup + **blind 2022 OOS** audit (`exit_oos.py` → `exit_5yr_oos_summary.csv`, `audit_frozen.csv.gz`, `45/45` audited, `max_err = 8.29e-10`, `max_inv = 0`, `0` forced, `0` dead):

| Rule | Exit Idea (Plain English) | Med Hold | Coin Flat | **2022 OOS** (DD) | **5y @5bp** | Worst DD | **5y Cal** | BE bp |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`tp_8p_1m`** | **48h timer + `+8%` take-profit** | `48h` | `64.8%` | **`+145.9%`** (`-31.1%`) | **`+236.4%`** | `-41.5%` | **`5.70`** | `44.5` |
| `tp_8p_72h` | 72h timer + `+8%` take-profit | `72h` | `55.4%` | `+137.6%` (`-35.3%`) | `+203.8%` | `-45.2%` | `4.51` | `45.1` |
| `base_48h` | Plain 48h timer (no TP) | `48h` | `65.3%` | `+120.0%` (`-35.6%`) | `+181.3%` | `-41.7%` | `4.34` | `48.2` |
| `vol_dry_prof` | Volume dries up (profit only) | `36h` | `69.3%` | `+101.9%` (`-30.6%`) | `+125.3%` | `-40.2%` | `3.12` | `31.4` |
| `tp8_stall_24h` | Stalled 24h + `+8%` TP | `29h` | `70.6%` | `+58.8%` (`-33.3%`) | `+146.8%` | `-49.2%` | `2.98` | `34.3` |
| `tp8_ema12_prof` | 12h MA break (profit only) + `+8%` TP | `31h` | `65.9%` | `+75.5%` (`-27.6%`) | `+125.7%` | `-45.3%` | `2.78` | `30.1` |
| `tp8_voldry_m12` | Volume dries up after 12h + `+8%` TP | `15h` | `80.4%` | `+60.4%` (`-29.5%`) | `+121.4%` | `-45.4%` | `2.68` | `26.2` |
| `tp8_room_flip` | 30-day direction flips + `+8%` TP | `10h` | `70.5%` | **`+146.0%`** (`-24.4%`) | `+113.3%` | `-49.9%` | `2.27` | `20.8` |
| `vol_dry_1x` | Volume dries up below normal | `12h` | `83.0%` | `+119.7%` (`-24.8%`) | `+100.2%` | `-45.7%` | `2.20` | `25.2` |
| `tp8_rev_vol_48` | High-vol reversal candle + `+8%` TP | `10h` | `80.3%` | `+68.9%` (`-23.8%`) | `+63.1%` | `-47.1%` | `1.34` | `16.8` |
| `ema12_brk` | Fast 12h MA break (always) | `11h` | `87.0%` | `+60.9%` (`-23.3%`) | `+30.3%` | `-55.7%` | `0.54` | `12.7` |
| `rev_engulf` | Engulfing reversal candle | `7h` | `89.6%` | `+19.0%` (`-24.6%`) | `+12.7%` | `-51.3%` | `0.25` | `7.8` |

## Why?
After a 4-hour volatility burst, brief pauses, quiet volume, and dips across short moving averages in hours 6–24 are **normal digestion before the second leg of the move** (which peaks around hour 35). Reacting to them shakes you out right at the pause, pays extra fees, and misses the second leg. The only exit that consistently beat `base_48h` was taking profit on an actual big blow-off (`+8%`) and re-entering on a fresh burst (`tp_8p_1m`).
