"""Paper-trade tracker for the 5-leg Nifty 50 Micro-Wall Put Citadel strategy.

Strategy: NIFTY 29 DEC 26 (lot size 65)
Legs:
  1. BUY  65  x NIFTY 29 DEC 25450 CE
  2. BUY  65  x NIFTY 29 DEC 25250 PE
  3. BUY  65  x NIFTY 29 DEC 24900 PE
  4. SELL 65  x NIFTY 29 DEC 25400 CE
  5. SELL 130 x NIFTY 29 DEC 25100 PE
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, time as dtime
import gzip
import json
import os
from pathlib import Path
import time
from typing import Any
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")

UPSTOX_LTP_URL = "https://api.upstox.com/v2/market-quote/ltp"
UPSTOX_NSE_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)

SPOT_KEY = "NSE_INDEX|Nifty 50"
EXPIRY_DATE = "2026-12-29"

ENTRY_CHARGES_BUFFER = 128.0
UPSIDE_STOP = 25425.0
DOWNSIDE_STOP = 24980.0
PROFIT_TENT_PEAK = 25100.0
PEAK_BAND = 25.0

ENTRY_DATE_STR = "2026-12-28"
MARKET_OPEN_TIME = dtime(9, 15)
ENTRY_START_TIME = dtime(9, 30)
MARKET_CLOSE_TIME = dtime(15, 35)

BASE_DIR = Path(__file__).resolve().parent
ENTRY_PRICES_FILE = BASE_DIR / "entry_prices.json"
LOG_CSV_FILE = BASE_DIR / "citadel_paper_log.csv"

# Signed quantities: positive = BUY, negative = SELL
LEGS: list[dict[str, Any]] = [
    {
        "id": "ce_25450_buy",
        "label": "BUY 65 x NIFTY 29 DEC 25450 CE",
        "strike": 25450,
        "option_type": "CE",
        "qty": 65,
    },
    {
        "id": "pe_25250_buy",
        "label": "BUY 65 x NIFTY 29 DEC 25250 PE",
        "strike": 25250,
        "option_type": "PE",
        "qty": 65,
    },
    {
        "id": "pe_24900_buy",
        "label": "BUY 65 x NIFTY 29 DEC 24900 PE",
        "strike": 24900,
        "option_type": "PE",
        "qty": 65,
    },
    {
        "id": "ce_25400_sell",
        "label": "SELL 65 x NIFTY 29 DEC 25400 CE",
        "strike": 25400,
        "option_type": "CE",
        "qty": -65,
    },
    {
        "id": "pe_25100_sell",
        "label": "SELL 130 x NIFTY 29 DEC 25100 PE",
        "strike": 25100,
        "option_type": "PE",
        "qty": -130,
    },
]

# Resolved Upstox instrument keys for NIFTY 29 DEC 26 (verified via --find-keys)
INSTRUMENT_KEYS: dict[str, str] = {
    "ce_25450_buy": "NSE_FO|64035",
    "pe_25250_buy": "NSE_FO|63828",
    "pe_24900_buy": "NSE_FO|63763",
    "ce_25400_sell": "NSE_FO|64019",
    "pe_25100_sell": "NSE_FO|63788",
}

CSV_COLUMNS = [
    "timestamp_ist",
    "spot",
    "gross_pnl",
    "net_pnl",
    "note",
    *[leg["id"] for leg in LEGS],
]


def _normalize_expiry(raw_expiry: Any) -> str:
    """Convert Upstox expiry field (epoch ms or date string) to YYYY-MM-DD in IST."""
    if raw_expiry is None:
        return ""
    if isinstance(raw_expiry, (int, float)):
        return datetime.fromtimestamp(raw_expiry / 1000.0, tz=IST).strftime("%Y-%m-%d")
    text = str(raw_expiry).strip()
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000.0, tz=IST).strftime("%Y-%m-%d")
    return text[:10]


def find_instrument_keys() -> None:
    """Download Upstox NSE instrument master gzip and print keys for the 5 contracts."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()

    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))
    target_lookup = {(leg["strike"], leg["option_type"]): leg for leg in LEGS}
    found: dict[str, dict[str, Any]] = {}

    for inst in instruments:
        if inst.get("segment") != "NSE_FO":
            continue
        if inst.get("name") != "NIFTY":
            continue
        if _normalize_expiry(inst.get("expiry")) != EXPIRY_DATE:
            continue

        inst_type = inst.get("instrument_type")
        strike_raw = inst.get("strike_price")
        if inst_type not in ("CE", "PE") or strike_raw is None:
            continue

        key_pair = (int(round(float(strike_raw))), inst_type)
        leg = target_lookup.get(key_pair)
        if leg:
            found[leg["id"]] = inst

    print(f"\nMatches for NIFTY expiry {EXPIRY_DATE}:")
    for leg in LEGS:
        inst = found.get(leg["id"])
        if inst:
            print(
                f"  {leg['id']:<14} | {leg['label']:<32} | "
                f"key={inst['instrument_key']} | symbol={inst.get('trading_symbol')} | "
                f"lot_size={inst.get('lot_size')}"
            )
        else:
            print(f"  {leg['id']:<14} | {leg['label']:<32} | NOT FOUND")

    print("\nPaste this into INSTRUMENT_KEYS in citadel_paper_tracker.py:\n")
    print("INSTRUMENT_KEYS: dict[str, str] = {")
    for leg in LEGS:
        inst = found.get(leg["id"])
        value = inst["instrument_key"] if inst else f"NSE_FO|NOT_FOUND_{leg['strike']}_{leg['option_type']}"
        print(f'    "{leg["id"]}": "{value}",')
    print("}")


def validate_instrument_keys() -> None:
    """Abort early if placeholder instrument keys have not been replaced."""
    missing = [
        f"{leg_id}={key}"
        for leg_id, key in INSTRUMENT_KEYS.items()
        if not key or "REPLACE_" in key or "NOT_FOUND_" in key
    ]
    if missing:
        raise ValueError(
            "Placeholder instrument_key values detected: "
            + ", ".join(missing)
            + ". Run `python citadel_paper_tracker.py --find-keys` and update INSTRUMENT_KEYS."
        )


def fetch_ltps(access_token: str) -> tuple[float, dict[str, float]]:
    """Fetch Nifty 50 spot and all 5 leg LTPs from Upstox v2 LTP endpoint."""
    keys = [SPOT_KEY, *[INSTRUMENT_KEYS[leg["id"]] for leg in LEGS]]
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    params = {"instrument_key": ",".join(keys)}

    resp = requests.get(UPSTOX_LTP_URL, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    payload = resp.json()

    if payload.get("status") != "success":
        raise RuntimeError(f"Upstox API returned unexpected payload: {payload}")

    data = payload.get("data", {})
    by_token: dict[str, float] = {}
    for entry in data.values():
        token = entry.get("instrument_token")
        last_price = entry.get("last_price")
        if token is not None and last_price is not None:
            by_token[token] = float(last_price)

    if SPOT_KEY not in by_token:
        raise KeyError(f"Missing spot LTP for {SPOT_KEY} in response: {data}")

    spot = by_token[SPOT_KEY]
    leg_ltps: dict[str, float] = {}
    for leg in LEGS:
        inst_key = INSTRUMENT_KEYS[leg["id"]]
        if inst_key not in by_token:
            raise KeyError(
                f"Missing LTP for {leg['id']} ({inst_key}) in response: {data}"
            )
        leg_ltps[leg["id"]] = by_token[inst_key]

    return spot, leg_ltps


def load_or_create_entry_prices(
    timestamp_ist: str, spot: float, leg_ltps: dict[str, float]
) -> tuple[dict[str, float], bool]:
    """Load saved entry prices, or persist this first snapshot as the entry baseline."""
    if ENTRY_PRICES_FILE.exists():
        saved = json.loads(ENTRY_PRICES_FILE.read_text(encoding="utf-8"))
        return {leg["id"]: float(saved["legs"][leg["id"]]) for leg in LEGS}, False

    record = {
        "timestamp_ist": timestamp_ist,
        "spot": spot,
        "entry_charges_buffer": ENTRY_CHARGES_BUFFER,
        "legs": leg_ltps,
    }
    ENTRY_PRICES_FILE.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return dict(leg_ltps), True


def build_note(spot: float, is_entry: bool) -> str:
    """Build status / alert note for the snapshot."""
    notes: list[str] = []
    if is_entry:
        notes.append("ENTRY")
    if spot >= UPSIDE_STOP:
        notes.append(f"ALERT: UPSIDE STOP (>= {int(UPSIDE_STOP)})")
    elif spot <= DOWNSIDE_STOP:
        notes.append(f"ALERT: DOWNSIDE STOP (<= {int(DOWNSIDE_STOP)})")
    elif abs(spot - PROFIT_TENT_PEAK) <= PEAK_BAND:
        notes.append(f"NEAR TENT PEAK (~{int(PROFIT_TENT_PEAK)})")
    return " | ".join(notes) if notes else "OK"


def append_csv_row(row: dict[str, Any]) -> None:
    """Append one snapshot row to citadel_paper_log.csv, writing header if new."""
    file_exists = LOG_CSV_FILE.exists() and LOG_CSV_FILE.stat().st_size > 0
    with LOG_CSV_FILE.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


def get_skip_reason(now: datetime) -> str | None:
    """Return a reason string if this timestamp should be skipped, else None."""
    current_date = now.strftime("%Y-%m-%d")
    current_time = now.time()

    if not ENTRY_PRICES_FILE.exists():
        if current_date < ENTRY_DATE_STR:
            return f"Before entry date ({ENTRY_DATE_STR} IST)"
        if current_date == ENTRY_DATE_STR and current_time < ENTRY_START_TIME:
            return "Before 09:30 AM IST entry window"

    if current_time < MARKET_OPEN_TIME or current_time > MARKET_CLOSE_TIME:
        return "Outside market hours (09:15-15:35 IST)"

    return None


def run_snapshot(access_token: str, force: bool = False, dry_run: bool = False) -> None:
    """Fetch quotes, calculate P&L, save entry baseline if needed, and log CSV row."""
    validate_instrument_keys()

    now = datetime.now(IST)
    timestamp_ist = now.isoformat(timespec="seconds")

    if not force and not dry_run:
        skip_reason = get_skip_reason(now)
        if skip_reason:
            print(f"[{timestamp_ist}] SKIPPED: {skip_reason}")
            return

    spot, leg_ltps = fetch_ltps(access_token)

    if dry_run:
        print(f"[{timestamp_ist}] DRY RUN OK | Spot={spot:.2f}")
        for leg in LEGS:
            print(
                f"  {leg['id']:<14} | {leg['label']:<32} | LTP={leg_ltps[leg['id']]:.2f}"
            )
        print("No files written (entry_prices.json / citadel_paper_log.csv untouched).")
        return

    entry_prices, is_entry = load_or_create_entry_prices(timestamp_ist, spot, leg_ltps)

    gross_pnl = sum(
        (leg_ltps[leg["id"]] - entry_prices[leg["id"]]) * leg["qty"] for leg in LEGS
    )
    net_pnl = gross_pnl - ENTRY_CHARGES_BUFFER
    note = build_note(spot, is_entry)

    row: dict[str, Any] = {
        "timestamp_ist": timestamp_ist,
        "spot": f"{spot:.2f}",
        "gross_pnl": f"{gross_pnl:.2f}",
        "net_pnl": f"{net_pnl:.2f}",
        "note": note,
        **{leg["id"]: f"{leg_ltps[leg['id']]:.2f}" for leg in LEGS},
    }
    append_csv_row(row)

    print(
        f"[{timestamp_ist}] Spot={spot:.2f} | Gross P&L={gross_pnl:+.2f} | "
        f"Net P&L={net_pnl:+.2f} | {note}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Paper-trade tracker for Nifty 50 Micro-Wall Put Citadel (29 DEC 26)."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Fetch and log a single snapshot, then exit (for GitHub Actions).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass the IST entry-window / market-hours guard (for manual tests).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and print LTPs without writing entry_prices.json or citadel_paper_log.csv.",
    )
    parser.add_argument(
        "--find-keys",
        action="store_true",
        help="Download Upstox NSE instrument master and print instrument_key values.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=600,
        help="Polling interval in seconds when running continuously (default: 600).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.find_keys:
        find_instrument_keys()
        return

    access_token = os.environ["UPSTOX_ACCESS_TOKEN"]

    if args.once or args.dry_run:
        run_snapshot(access_token, force=args.force, dry_run=args.dry_run)
        return

    print(f"Starting continuous tracking every {args.interval}s (Ctrl+C to stop)...")
    while True:
        try:
            run_snapshot(access_token, force=args.force)
        except Exception as exc:
            print(f"[{datetime.now(IST).isoformat(timespec='seconds')}] ERROR: {exc}")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
