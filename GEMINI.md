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

## Conventions & Files
- **Timezone:** Always use `Asia/Kolkata` (IST).
- **Secrets:** Read `UPSTOX_ACCESS_TOKEN` strictly from the environment variable (never hardcode or commit tokens).
- **Tracker script:** `citadel_paper_tracker.py` (`--find-keys` to resolve exact Upstox `instrument_key` values, `--once` for single-shot GitHub Actions runs).
- **Persisted state:** `entry_prices.json` (first snapshot prices, created once) and `citadel_paper_log.csv` (append-only snapshot log).
- **Automation:** `.github/workflows/citadel.yml` runs every 10 minutes from 9:00 AM–3:50 PM IST on Mon–Tue (`cron: '*/10 9-15 * * 1-2'`, `timezone: 'Asia/Kolkata'`).
