"""Multi-strategy paper-trade tracker for Nifty 50 options (expiry 29 DEC 26, lot size 65).

Fetches Nifty 50 spot + all unique option keys in ONE Upstox v2 LTP API call,
then logs each strategy independently plus a side-by-side summary_log.csv.

Tracked strategies:
  1. citadel_25400         — Original Micro-Wall Put Citadel (for ~25,400 open)
  2. citadel_25300         — Micro-Wall Put Citadel shifted -100 pts (for ~25,300 open)
  3. citadel_25200         — Micro-Wall Put Citadel shifted -200 pts (for ~25,200 open)
  4. iron_condor_25300     — Neutral Iron Condor baseline (25200 PE / 25400 CE short)
  5. bear_put_spread_25300 — Simple 2-leg Bear Put Spread (25300 PE / 25100 PE)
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

ENTRY_DATE_STR = "2026-12-28"
MARKET_OPEN_TIME = dtime(9, 15)
ENTRY_START_TIME = dtime(9, 30)
MARKET_CLOSE_TIME = dtime(15, 35)

BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "logs"
SUMMARY_CSV_FILE = BASE_DIR / "summary_log.csv"

# Resolved Upstox instrument keys for NIFTY 29 DEC 26 (verified via NSE.json.gz)
OPTION_KEYS: dict[tuple[int, str], str] = {
    (24700, "PE"): "NSE_FO|63732",
    (24800, "PE"): "NSE_FO|63746",
    (24900, "PE"): "NSE_FO|63763",
    (25000, "PE"): "NSE_FO|71504",
    (25050, "PE"): "NSE_FO|63782",
    (25100, "PE"): "NSE_FO|63788",
    (25150, "PE"): "NSE_FO|63793",
    (25200, "CE"): "NSE_FO|63821",
    (25200, "PE"): "NSE_FO|63822",
    (25250, "CE"): "NSE_FO|63827",
    (25250, "PE"): "NSE_FO|63828",
    (25300, "CE"): "NSE_FO|63920",
    (25300, "PE"): "NSE_FO|63922",
    (25350, "CE"): "NSE_FO|63989",
    (25400, "CE"): "NSE_FO|64019",
    (25450, "CE"): "NSE_FO|64035",
    (25500, "CE"): "NSE_FO|55328",
}


def _citadel_legs(center: int) -> list[dict[str, Any]]:
    """Build the 5-leg Micro-Wall Put Citadel centered at `center`."""
    return [
        {"id": f"ce_{center + 50}_buy", "label": f"BUY 65 x {center + 50} CE", "strike": center + 50, "option_type": "CE", "qty": 65},
        {"id": f"pe_{center - 150}_buy", "label": f"BUY 65 x {center - 150} PE", "strike": center - 150, "option_type": "PE", "qty": 65},
        {"id": f"pe_{center - 500}_buy", "label": f"BUY 65 x {center - 500} PE", "strike": center - 500, "option_type": "PE", "qty": 65},
        {"id": f"ce_{center}_sell", "label": f"SELL 65 x {center} CE", "strike": center, "option_type": "CE", "qty": -65},
        {"id": f"pe_{center - 300}_sell", "label": f"SELL 130 x {center - 300} PE", "strike": center - 300, "option_type": "PE", "qty": -130},
    ]


# Keep citadel_25400 writing to entry_prices.json & citadel_paper_log.csv for backwards compatibility
STRATEGIES: list[dict[str, Any]] = [
    {
        "name": "citadel_25400",
        "charges": 128.0,
        "entry_file": BASE_DIR / "entry_prices.json",
        "log_file": BASE_DIR / "citadel_paper_log.csv",
        "legs": _citadel_legs(25400),
        "upside_stop": 25425.0,
        "downside_stop": 24980.0,
        "peak": 25100.0,
        "peak_band": 25.0,
    },
    {
        "name": "citadel_25300",
        "charges": 128.0,
        "entry_file": LOGS_DIR / "citadel_25300_entry.json",
        "log_file": LOGS_DIR / "citadel_25300_log.csv",
        "legs": _citadel_legs(25300),
        "upside_stop": 25325.0,
        "downside_stop": 24880.0,
        "peak": 25000.0,
        "peak_band": 25.0,
    },
    {
        "name": "citadel_25200",
        "charges": 128.0,
        "entry_file": LOGS_DIR / "citadel_25200_entry.json",
        "log_file": LOGS_DIR / "citadel_25200_log.csv",
        "legs": _citadel_legs(25200),
        "upside_stop": 25225.0,
        "downside_stop": 24780.0,
        "peak": 24900.0,
        "peak_band": 25.0,
    },
    {
        "name": "iron_condor_25300",
        "charges": 103.0,
        "entry_file": LOGS_DIR / "iron_condor_25300_entry.json",
        "log_file": LOGS_DIR / "iron_condor_25300_log.csv",
        "legs": [
            {"id": "ce_25400_sell", "label": "SELL 65 x 25400 CE", "strike": 25400, "option_type": "CE", "qty": -65},
            {"id": "ce_25500_buy", "label": "BUY 65 x 25500 CE", "strike": 25500, "option_type": "CE", "qty": 65},
            {"id": "pe_25200_sell", "label": "SELL 65 x 25200 PE", "strike": 25200, "option_type": "PE", "qty": -65},
            {"id": "pe_25100_buy", "label": "BUY 65 x 25100 PE", "strike": 25100, "option_type": "PE", "qty": 65},
        ],
        "upside_stop": 25425.0,
        "downside_stop": 25175.0,
        "range_low": 25200.0,
        "range_high": 25400.0,
    },
    {
        "name": "bear_put_spread_25300",
        "charges": 52.0,
        "entry_file": LOGS_DIR / "bear_put_spread_25300_entry.json",
        "log_file": LOGS_DIR / "bear_put_spread_25300_log.csv",
        "legs": [
            {"id": "pe_25300_buy", "label": "BUY 65 x 25300 PE", "strike": 25300, "option_type": "PE", "qty": 65},
            {"id": "pe_25100_sell", "label": "SELL 65 x 25100 PE", "strike": 25100, "option_type": "PE", "qty": -65},
        ],
        "upside_stop": 25350.0,
        "target_low": 25100.0,
    },
]

SUMMARY_COLUMNS = [
    "timestamp_ist",
    "spot",
    *[
        col
        for s in STRATEGIES
        for col in (f"{s['name']}_gross", f"{s['name']}_net", f"{s['name']}_note")
    ],
    "best_strategy",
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


def _all_needed_pairs() -> list[tuple[int, str]]:
    pairs: set[tuple[int, str]] = set()
    for s in STRATEGIES:
        for leg in s["legs"]:
            pairs.add((leg["strike"], leg["option_type"]))
    return sorted(pairs)


def find_instrument_keys() -> None:
    """Download Upstox NSE instrument master gzip and print keys for all strategies."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()

    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))
    needed = set(_all_needed_pairs())
    found: dict[tuple[int, str], dict[str, Any]] = {}

    for inst in instruments:
        if inst.get("segment") != "NSE_FO" or inst.get("name") != "NIFTY":
            continue
        if _normalize_expiry(inst.get("expiry")) != EXPIRY_DATE:
            continue
        inst_type = inst.get("instrument_type")
        strike_raw = inst.get("strike_price")
        if inst_type not in ("CE", "PE") or strike_raw is None:
            continue
        pair = (int(round(float(strike_raw))), inst_type)
        if pair in needed:
            found[pair] = inst

    print(f"\nMatches for NIFTY expiry {EXPIRY_DATE} ({len(found)}/{len(needed)}):")
    for pair in sorted(needed):
        inst = found.get(pair)
        if inst:
            print(
                f"  {pair[0]} {pair[1]} -> {inst['instrument_key']} "
                f"| {inst.get('trading_symbol')} | lot_size={inst.get('lot_size')}"
            )
        else:
            print(f"  {pair[0]} {pair[1]} -> NOT FOUND")


def validate_instrument_keys() -> None:
    """Abort early if any required strike/type is missing a valid Upstox key."""
    missing = []
    for pair in _all_needed_pairs():
        key = OPTION_KEYS.get(pair, "")
        if not key or "REPLACE_" in key or "NOT_FOUND_" in key:
            missing.append(f"{pair[0]} {pair[1]}")
    if missing:
        raise ValueError(
            "Missing instrument_key values for: "
            + ", ".join(missing)
            + ". Run `python citadel_paper_tracker.py --find-keys`."
        )


def fetch_all_ltps(access_token: str) -> tuple[float, dict[tuple[int, str], float]]:
    """Fetch Nifty 50 spot and all unique option LTPs in ONE Upstox v2 LTP call."""
    pairs = _all_needed_pairs()
    token_to_pair = {OPTION_KEYS[pair]: pair for pair in pairs}
    keys = [SPOT_KEY, *token_to_pair.keys()]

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

    by_token: dict[str, float] = {}
    for entry in payload.get("data", {}).values():
        token = entry.get("instrument_token")
        last_price = entry.get("last_price")
        if token is not None and last_price is not None:
            by_token[token] = float(last_price)

    if SPOT_KEY not in by_token:
        raise KeyError(f"Missing spot LTP for {SPOT_KEY}")

    option_ltps: dict[tuple[int, str], float] = {}
    for token, pair in token_to_pair.items():
        if token not in by_token:
            raise KeyError(f"Missing LTP for {pair[0]} {pair[1]} ({token})")
        option_ltps[pair] = by_token[token]

    return by_token[SPOT_KEY], option_ltps


def load_or_create_entry(
    strategy: dict[str, Any],
    timestamp_ist: str,
    spot: float,
    leg_ltps: dict[str, float],
) -> tuple[dict[str, float], bool]:
    """Load saved entry prices for one strategy, or persist this first snapshot."""
    entry_file: Path = strategy["entry_file"]
    if entry_file.exists():
        saved = json.loads(entry_file.read_text(encoding="utf-8"))
        return {leg["id"]: float(saved["legs"][leg["id"]]) for leg in strategy["legs"]}, False

    entry_file.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "strategy": strategy["name"],
        "timestamp_ist": timestamp_ist,
        "spot": spot,
        "entry_charges_buffer": strategy["charges"],
        "legs": leg_ltps,
    }
    entry_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return dict(leg_ltps), True


def build_note(strategy: dict[str, Any], spot: float, is_entry: bool) -> str:
    """Build status / alert note for one strategy."""
    notes: list[str] = []
    if is_entry:
        notes.append("ENTRY")
    if "upside_stop" in strategy and spot >= strategy["upside_stop"]:
        notes.append(f"ALERT: UPSIDE STOP (>= {int(strategy['upside_stop'])})")
    elif "downside_stop" in strategy and spot <= strategy["downside_stop"]:
        notes.append(f"ALERT: DOWNSIDE STOP (<= {int(strategy['downside_stop'])})")
    elif "target_low" in strategy and spot <= strategy["target_low"]:
        notes.append(f"TARGET HIT (<= {int(strategy['target_low'])})")
    elif "peak" in strategy and abs(spot - strategy["peak"]) <= strategy.get("peak_band", 25.0):
        notes.append(f"NEAR TENT PEAK (~{int(strategy['peak'])})")
    elif "range_low" in strategy and strategy["range_low"] <= spot <= strategy["range_high"]:
        notes.append("IN RANGE")
    return " | ".join(notes) if notes else "OK"


def append_csv_row(csv_file: Path, columns: list[str], row: dict[str, Any]) -> None:
    """Append one row to a CSV file, creating parent dir and header if needed."""
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    file_exists = csv_file.exists() and csv_file.stat().st_size > 0
    with csv_file.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


def get_skip_reason(now: datetime) -> str | None:
    """Return a reason string if this timestamp should be skipped, else None."""
    current_date = now.strftime("%Y-%m-%d")
    current_time = now.time()

    any_missing_entry = any(not s["entry_file"].exists() for s in STRATEGIES)
    if any_missing_entry:
        if current_date < ENTRY_DATE_STR:
            return f"Before entry date ({ENTRY_DATE_STR} IST)"
        if current_date == ENTRY_DATE_STR and current_time < ENTRY_START_TIME:
            return "Before 09:30 AM IST entry window"

    if current_time < MARKET_OPEN_TIME or current_time > MARKET_CLOSE_TIME:
        return "Outside market hours (09:15-15:35 IST)"

    return None


def run_snapshot(access_token: str, force: bool = False, dry_run: bool = False) -> None:
    """Fetch all quotes once and update all strategy logs + summary_log.csv."""
    validate_instrument_keys()

    now = datetime.now(IST)
    timestamp_ist = now.isoformat(timespec="seconds")

    if not force and not dry_run:
        skip_reason = get_skip_reason(now)
        if skip_reason:
            print(f"[{timestamp_ist}] SKIPPED: {skip_reason}")
            return

    spot, option_ltps = fetch_all_ltps(access_token)

    if dry_run:
        print(f"[{timestamp_ist}] DRY RUN OK | Spot={spot:.2f} | {len(STRATEGIES)} strategies")
        for s in STRATEGIES:
            net_cash = sum(
                -leg["qty"] * option_ltps[(leg["strike"], leg["option_type"])]
                for leg in s["legs"]
            )
            credit_tag = "CREDIT" if net_cash >= 0 else "DEBIT"
            print(f"  {s['name']:<22} | entry {credit_tag}={net_cash:+.2f} | charges={s['charges']:.0f}")
            for leg in s["legs"]:
                ltp = option_ltps[(leg["strike"], leg["option_type"])]
                print(f"      {leg['label']:<22} | LTP={ltp:.2f}")
        print("No files written.")
        return

    summary_row: dict[str, Any] = {
        "timestamp_ist": timestamp_ist,
        "spot": f"{spot:.2f}",
    }
    net_results: list[tuple[float, str]] = []

    print(f"[{timestamp_ist}] Spot={spot:.2f}")
    for s in STRATEGIES:
        leg_ltps = {
            leg["id"]: option_ltps[(leg["strike"], leg["option_type"])]
            for leg in s["legs"]
        }
        entry_prices, is_entry = load_or_create_entry(s, timestamp_ist, spot, leg_ltps)
        gross_pnl = sum(
            (leg_ltps[leg["id"]] - entry_prices[leg["id"]]) * leg["qty"]
            for leg in s["legs"]
        )
        net_pnl = gross_pnl - s["charges"]
        note = build_note(s, spot, is_entry)

        columns = ["timestamp_ist", "spot", "gross_pnl", "net_pnl", "note", *[leg["id"] for leg in s["legs"]]]
        row = {
            "timestamp_ist": timestamp_ist,
            "spot": f"{spot:.2f}",
            "gross_pnl": f"{gross_pnl:.2f}",
            "net_pnl": f"{net_pnl:.2f}",
            "note": note,
            **{leg["id"]: f"{leg_ltps[leg['id']]:.2f}" for leg in s["legs"]},
        }
        append_csv_row(s["log_file"], columns, row)

        summary_row[f"{s['name']}_gross"] = f"{gross_pnl:.2f}"
        summary_row[f"{s['name']}_net"] = f"{net_pnl:.2f}"
        summary_row[f"{s['name']}_note"] = note
        net_results.append((net_pnl, s["name"]))

        print(f"  {s['name']:<22} | Gross={gross_pnl:+8.2f} | Net={net_pnl:+8.2f} | {note}")

    best_net, best_name = max(net_results, key=lambda item: item[0])
    summary_row["best_strategy"] = f"{best_name} ({best_net:+.2f})"
    append_csv_row(SUMMARY_CSV_FILE, SUMMARY_COLUMNS, summary_row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Multi-strategy Nifty 50 options paper-trade tracker (29 DEC 26)."
    )
    parser.add_argument("--once", action="store_true", help="Log one snapshot and exit.")
    parser.add_argument("--force", action="store_true", help="Bypass IST entry/market-hours guard.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print LTPs without writing files.")
    parser.add_argument("--find-keys", action="store_true", help="Lookup Upstox instrument_key values.")
    parser.add_argument("--interval", type=int, default=600, help="Loop interval in seconds (default: 600).")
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
