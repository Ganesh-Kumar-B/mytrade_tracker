# MyTrade Tracker (`mytrade_tracker`)

Automated **paper-trading tracker** (no live orders, zero real money) for Nifty 50 options using the **Upstox Developer API v2** (read-only LTP quotes) and **GitHub Actions**, triggered every 10 minutes via `cron-job.org`.

> **Current Experiment:** `NIFTY 29 DEC 26` expiry (lot size `65`) — comparing 5 strategies side-by-side from **Mon Dec 28, 2026 (`09:30 AM IST`)** through **Tue Dec 29, 2026 (`15:35 IST`)**.

## Tracked Strategies

All 5 strategies fetch `NSE_INDEX|Nifty 50` + 17 unique option contracts in **1 single Upstox v2 LTP API call** per run. See [GEMINI.md](GEMINI.md) for full rules and alert thresholds.

| Strategy | Type | Charges Buffer | Log Files |
| :--- | :--- | :---: | :--- |
| **`citadel_25200`** *(primary watch)* | 5-leg Micro-Wall Put Citadel (centered 25,200) | ₹128 | `logs/citadel_25200_{entry.json,log.csv}` |
| **`citadel_25300`** | 5-leg Micro-Wall Put Citadel (centered 25,300) | ₹128 | `logs/citadel_25300_{entry.json,log.csv}` |
| **`citadel_25400`** | 5-leg Micro-Wall Put Citadel (centered 25,400) | ₹128 | `entry_prices.json`, `citadel_paper_log.csv` |
| **`iron_condor_25300`** | Neutral Iron Condor (`25200 PE` / `25400 CE` short) | ₹103 | `logs/iron_condor_25300_{entry.json,log.csv}` |
| **`bear_put_spread_25300`** | 2-leg Bear Put Spread (`25300 PE` / `25100 PE`) | ₹52 | `logs/bear_put_spread_25300_{entry.json,log.csv}` |

Side-by-side P&L across every 10-minute snapshot is recorded in **`summary_log.csv`**.

## How Automation Works

1. **`cron-job.org`** sends a `POST` request every 10 minutes (`*/10 9-15 * * 1-2`, `Asia/Kolkata`) to:
   ```text
   https://api.github.com/repos/Ganesh-Kumar-B/mytrade_tracker/actions/workflows/citadel.yml/dispatches
   ```
   *(Body: `{"ref":"main"}`, authenticated with a fine-grained GitHub PAT scoped to `Actions: Read and write`.)*
2. **GitHub Actions** (`.github/workflows/citadel.yml`) runs `python citadel_paper_tracker.py --once` using the `UPSTOX_ACCESS_TOKEN` repository secret.
3. The script skips runs outside **`09:15–15:35 IST`** (and won't lock entries before **`09:30 AM IST`** on entry day unless `--force` is passed).
4. Updated CSV/JSON snapshots are committed back to `main` automatically with `[skip ci]`.

## Setup

### 1. Generate a read-only Upstox Analytics Token
1. Go to **Upstox Developer Apps** → **Analytics** tab and generate an **Analytics Token**.
   - Free, **read-only**, lasts **1 year**, and works for Market Quote LTP without a static IP or daily refresh.
2. Add it to GitHub: **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:
   - Name: `UPSTOX_ACCESS_TOKEN`
   - Value: your Upstox token

### 2. Local usage & CLI flags
```bash
pip install -r requirements.txt

# Resolve Upstox instrument_key values (no token required)
python citadel_paper_tracker.py --find-keys

# Fetch & print live LTPs without writing files
python citadel_paper_tracker.py --dry-run

# Log a single snapshot (add --force to bypass IST market-hours guard)
python citadel_paper_tracker.py --once
```

### 3. GitHub Pages Dashboard (Optional)
- Live URL (once enabled on a public repo or GitHub Pro): `https://ganesh-kumar-b.github.io/mytrade_tracker/`
- **Settings** → **Pages** → Source: `Deploy from a branch` → Branch: `main` / `/ (root)` → **Save**.
- No secrets are committed in this repo — `UPSTOX_ACCESS_TOKEN` stays hidden inside GitHub Secrets.

## Notes
- For **educational & paper-trading** purposes only — no live orders are ever placed and nothing here is financial advice.
- Remember to update the `cron-job.org` URL whenever the repository name changes, and renew your fine-grained GitHub PAT before it expires.
