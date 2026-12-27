# Micro-Wall Put Citadel Paper Tracker

Paper-trades the 5-leg **Nifty 50 Micro-Wall Put Citadel** (`29 DEC 26`, lot size `65`) using the Upstox Developer API v2 and GitHub Actions. See [GEMINI.md](GEMINI.md) for full strategy rules and alert thresholds.

## Setup

### 1. Resolve exact Upstox `instrument_key` values
Run the helper locally (no token needed for the public instrument master):

```bash
pip install -r requirements.txt
python citadel_paper_tracker.py --find-keys
```

Copy the printed `INSTRUMENT_KEYS` dictionary into `citadel_paper_tracker.py`.

### 2. Push to a private GitHub repository
1. Create a **private** repository on GitHub (e.g., `citadel-tracker`), with no README/license initialized.
2. Commit and push from this folder:

```bash
git add .
git commit -m "Initial Citadel paper tracker setup"
git branch -M main
git remote add origin https://github.com/<your-username>/citadel-tracker.git
git push -u origin main
```

### 3. Add the `UPSTOX_ACCESS_TOKEN` secret
1. Go to your **Upstox Developer Apps** page and generate an **Analytics Token** (under the *Analytics* tab).
   - It is **read-only**, lasts **1 year**, and works for Market Quote LTP APIs without a static IP or daily refresh.
   - *(Alternatively, a standard OAuth access token also works, but expires daily at 3:30 AM IST and must be refreshed before market open.)*
2. Go to your GitHub repo → **Settings** → **Secrets and variables** → **Actions**.
3. Click **New repository secret**.
4. Name: `UPSTOX_ACCESS_TOKEN`
5. Value: paste your Upstox token.

### 4. Test and monitor
- Trigger a manual test from **Actions** → **Citadel Paper Tracker** → **Run workflow**.
- Scheduled runs trigger every 10 minutes between 9:00 AM and 3:50 PM IST on Mon–Tue (`*/10 9-15 * * 1-2`, `Asia/Kolkata`).
- The script automatically skips runs outside **09:15–15:35 IST** and won't lock `entry_prices.json` before **09:30 AM IST on Mon Dec 28, 2026** (pass `--force` locally to bypass).
- Results are committed back to `entry_prices.json` (created on the first snapshot) and `citadel_paper_log.csv`.
