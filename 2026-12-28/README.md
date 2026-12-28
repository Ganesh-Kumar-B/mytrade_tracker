# 2026-12-28 — Far-OTM 2-Leg Credit Spread Paper Trade

Standalone paper-trade setup created on **Mon Dec 28, 2026 (IST)** to track **₹25k-friendly 2-leg far-OTM Nifty 50 credit spreads** (50-pt wing, next weekly expiry after `2026-12-29`). Completely isolated from the root `29 DEC 26` expiry tracker.

## Tracked Strategies (`lot size 65`, `₹52` entry charges buffer each)

| Strategy | Legs | Stop Zone | Logs |
| :--- | :--- | :---: | :--- |
| **`bull_put_spread_25100`** | `BUY 65 x 25050 PE` / `SELL 65 x 25100 PE` | Spot `<= 25,100` | `logs/bull_put_spread_25100_{entry.json,log.csv}` |
| **`bear_call_spread_25600`** | `BUY 65 x 25650 CE` / `SELL 65 x 25600 CE` | Spot `>= 25,600` | `logs/bear_call_spread_25600_{entry.json,log.csv}` |

Side-by-side comparison is logged to `2026-12-28/summary_log.csv`.

## Double Calendar Paper Trades (`lot size 65`, `₹103` 4-leg entry charges buffer each)

Tracked by `2026-12-28/double_calendar_tracker.py` (uses `2026-12-28/double_calendar_keys.json`, logs to `2026-12-28/double_calendar_summary_log.csv`):

| Strategy | Legs | Tent Range | Logs |
| :--- | :--- | :---: | :--- |
| **`double_calendar_dec29_jan05`** *(Option A)* | `SELL 25200 PE` / `SELL 25500 CE` (`29 DEC 26`) + `BUY 25200 PE` / `BUY 25500 CE` (`05 JAN 27`) | `25,200 – 25,500` | `logs/double_calendar_dec29_jan05_{entry.json,log.csv}` |
| **`double_calendar_jan05_jan12`** *(Option B)* | `SELL 25200 PE` / `SELL 25500 CE` (`05 JAN 27`) + `BUY 25200 PE` / `BUY 25500 CE` (`12 JAN 27`) | `25,200 – 25,500` | `logs/double_calendar_jan05_jan12_{entry.json,log.csv}` |

## Quick Usage

```bash
# 1. Resolve next weekly expiry instrument keys (no token required)
python 2026-12-28/credit_spread_tracker.py --find-keys

# 2. Dry run (requires UPSTOX_ACCESS_TOKEN in env)
python 2026-12-28/credit_spread_tracker.py --dry-run

# 3. Log a snapshot (add --force outside 09:15–15:35 IST)
python 2026-12-28/credit_spread_tracker.py --once
```

*(Paper trading only — no live orders, no hardcoded secrets.)*
