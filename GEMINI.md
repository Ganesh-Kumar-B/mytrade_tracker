# Micro-Wall Put Citadel — Project Rules

## Strategy Overview
- **Name:** 5-leg Micro-Wall Put Citadel
- **Underlying:** Nifty 50 (`NSE_INDEX|Nifty 50`)
- **Expiry:** 29 DEC 26 (`2026-12-29`)
- **Lot Size:** 65
- **Broker / Market Data:** Upstox Developer API v2 (`https://api.upstox.com/v2/market-quote/ltp`)
- **Execution Mode:** Paper trading (LTP snapshot logging only; no live order placement)

## Option Legs
1. `BUY  65  x NIFTY 29 DEC 25450 CE` (`+65`)
2. `BUY  65  x NIFTY 29 DEC 25250 PE` (`+65`)
3. `BUY  65  x NIFTY 29 DEC 24900 PE` (`+65`)
4. `SELL 65  x NIFTY 29 DEC 25400 CE` (`-65`)
5. `SELL 130 x NIFTY 29 DEC 25100 PE` (`-130`)

## Entry & Cost Assumptions
- **Spot target at entry:** ~25,400
- **Entry window:** Mon Dec 28, 2026, 9:30–9:45 AM IST
- **Entry charges buffer:** ₹128 (subtracted from gross P&L for `net_pnl`)
- **Estimated round-trip charges:** ~₹248 if squared off

## Risk & Payoff Alerts
- **Upside stop:** Nifty spot `>= 25,425`
- **Downside stop:** Nifty spot `<= 24,980`
- **Profit tent peak:** Nifty spot at `25,100`

## Tracked Comparison Strategies (All `29 DEC 26`, lot size `65`)
All 5 strategies are fetched in **1 single Upstox LTP call** and compared side-by-side in `summary_log.csv`:
1. **`citadel_25400`** *(original, writes `entry_prices.json` & `citadel_paper_log.csv`)* — centered at `25,400`, ₹128 charges buffer
2. **`citadel_25300`** *(writes `logs/citadel_25300_*.{json,csv}`)* — shifted −100 pts (centered at `25,300`), ₹128 charges buffer
3. **`citadel_25200`** *(writes `logs/citadel_25200_*.{json,csv}`)* — shifted −200 pts (centered at `25,200`), ₹128 charges buffer
4. **`iron_condor_25300`** *(writes `logs/iron_condor_25300_*.{json,csv}`)* — `SELL 25400 CE / BUY 25500 CE` + `SELL 25200 PE / BUY 25100 PE`, ₹103 charges buffer
5. **`bear_put_spread_25300`** *(writes `logs/bear_put_spread_25300_*.{json,csv}`)* — `BUY 25300 PE / SELL 25100 PE`, ₹52 charges buffer

## Conventions & Files
- **Timezone:** Always use `Asia/Kolkata` (IST).
- **Secrets:** Read `UPSTOX_ACCESS_TOKEN` strictly from the environment variable (never hardcode or commit tokens).
- **Tracker script:** `citadel_paper_tracker.py` (`--find-keys`, `--once`, `--force`, `--dry-run`).
- **Persisted state:** `entry_prices.json` & `citadel_paper_log.csv` (`citadel_25400`), `logs/<strategy>_entry.json` & `logs/<strategy>_log.csv` (other 4 strategies), and `summary_log.csv` (side-by-side comparison).
- **Automation:** External `cron-job.org` (`*/10 9-15 * * 1-2`, `Asia/Kolkata`) triggers `.github/workflows/citadel.yml` via `workflow_dispatch` (`{"ref":"main"}`).
