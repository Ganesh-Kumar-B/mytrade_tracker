"""Standalone paper-trade tracker for two Nifty 50 Double Calendar Spreads.

Created: 2026-12-28 (IST)
Isolated inside 2026-12-28/ so the root 29 DEC 26 tracker stays untouched.

Strategies (lot size 65, Rs 103 4-leg entry charges buffer each):
  1. double_calendar_dec29_jan05 — Option A (1-day test on Tue Dec 29 expiry)
       SELL 65 x 25200 PE (2026-12-29) / BUY 65 x 25200 PE (2027-01-05)
       SELL 65 x 25500 CE (2026-12-29) / BUY 65 x 25500 CE (2027-01-05)
  2. double_calendar_jan05_jan12 — Option B (multi-day test into 05 JAN 27)
       SELL 65 x 25200 PE (2027-01-05) / BUY 65 x 25200 PE (2027-01-12)
       SELL 65 x 25500 CE (2027-01-05) / BUY 65 x 25500 CE (2027-01-12)

Both strategies are fetched in ONE single Upstox v2 LTP call.
If Option A's 2026-12-29 legs are absent after expiry, Option A is skipped gracefully
so Option B keeps logging cleanly.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, time as dtime
import gzip
import json
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")
UPSTOX_LTP_URL = "https://api.upstox.com/v2/market-quote/ltp"
UPSTOX_NSE_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)

SPOT_KEY = "NSE_INDEX|Nifty 50"
MARKET_OPEN_TIME = dtime(9, 15)
MARKET_CLOSE_TIME = dtime(15, 35)

BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "logs"
CONFIG_FILE = BASE_DIR / "double_calendar_keys.json"
SUMMARY_CSV_FILE = BASE_DIR / "double_calendar_summary_log.csv"

FRONT_EXPIRY_A = "2026-12-29"
BACK_EXPIRY_A = "2027-01-05"
BACK_EXPIRY_B = "2027-01-12"

STRATEGIES: list[dict[str, Any]] = [
    {
        "name": "double_calendar_dec29_jan05",
        "charges": 103.0,
        "tent_low": 25200.0,
        "tent_high": 25500.0,
        "front_expiry": FRONT_EXPIRY_A,
        "back_expiry": BACK_EXPIRY_A,
        "entry_file": LOGS_DIR / "double_calendar_dec29_jan05_entry.json",
        "log_file": LOGS_DIR / "double_calendar_dec29_jan05_log.csv",
        "legs": [
            {"id": "pe_25200_short", "label": "SELL 65 x 25200 PE (front)", "strike": 25200, "option_type": "PE", "expiry": FRONT_EXPIRY_A, "qty": -65},
            {"id": "pe_25200_long", "label": "BUY  65 x 25200 PE (back)", "strike": 25200, "option_type": "PE", "expiry": BACK_EXPIRY_A, "qty": 65},
            {"id": "ce_25500_short", "label": "SELL 65 x 25500 CE (front)", "strike": 25500, "option_type": "CE", "expiry": FRONT_EXPIRY_A, "qty": -65},
            {"id": "ce_25500_long", "label": "BUY  65 x 25500 CE (back)", "strike": 25500, "option_type": "CE", "expiry": BACK_EXPIRY_A, "qty": 65},
        ],
    },
    {
        "name": "double_calendar_jan05_jan12",
        "charges": 103.0,
        "tent_low": 25200.0,
        "tent_high": 25500.0,
        "front_expiry": BACK_EXPIRY_A,
        "back_expiry": BACK_EXPIRY_B,
        "entry_file": LOGS_DIR / "double_calendar_jan05_jan12_entry.json",
        "log_file": LOGS_DIR / "double_calendar_jan05_jan12_log.csv",
        "legs": [
            {"id": "pe_25200_short", "label": "SELL 65 x 25200 PE (front)", "strike": 25200, "option_type": "PE", "expiry": BACK_EXPIRY_A, "qty": -65},
            {"id": "pe_25200_long", "label": "BUY  65 x 25200 PE (back)", "strike": 25200, "option_type": "PE", "expiry": BACK_EXPIRY_B, "qty": 65},
            {"id": "ce_25500_short", "label": "SELL 65 x 25500 CE (front)", "strike": 25500, "option_type": "CE", "expiry": BACK_EXPIRY_A, "qty": -65},
            {"id": "ce_25500_long", "label": "BUY  65 x 25500 CE (back)", "strike": 25500, "option_type": "CE", "expiry": BACK_EXPIRY_B, "qty": 65},
        ],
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
    if raw_expiry is None:
        return ""
    if isinstance(raw_expiry, (int, float)):
        return datetime.fromtimestamp(raw_expiry / 1000.0, tz=IST).strftime("%Y-%m-%d")
    text = str(raw_expiry).strip()
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000.0, tz=IST).strftime("%Y-%m-%d")
    return text[:10]


def _leg_key_id(expiry: str, strike: int, option_type: str) -> str:
    return f"{expiry}_{strike}_{option_type}"


def _needed_contracts() -> list[tuple[str, int, str]]:
    seen: set[tuple[str, int, str]] = set()
    for s in STRATEGIES:
        for leg in s["legs"]:
            seen.add((leg["expiry"], leg["strike"], leg["option_type"]))
    return sorted(seen)


def find_and_save_keys() -> dict[str, Any]:
    """Download Upstox NSE instrument master and resolve all double calendar keys."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))

    needed = set(_needed_contracts())
    keys: dict[str, str] = {}
    meta: dict[str, dict[str, Any]] = {}
    available_expiries: set[str] = set()

    for inst in instruments:
        if (
            inst.get("segment") != "NSE_FO"
            or inst.get("name") != "NIFTY"
            or inst.get("instrument_type") not in ("CE", "PE")
            or inst.get("strike_price") is None
        ):
            continue
        expiry = _normalize_expiry(inst.get("expiry"))
        if expiry:
            available_expiries.add(expiry)
        triple = (expiry, int(round(float(inst["strike_price"]))), inst["instrument_type"])
        if triple in needed:
            cid = _leg_key_id(*triple)
            keys[cid] = inst["instrument_key"]
            meta[cid] = {
                "instrument_key": inst["instrument_key"],
                "trading_symbol": inst.get("trading_symbol"),
                "lot_size": inst.get("lot_size"),
                "expiry": expiry,
            }

    missing = [_leg_key_id(*t) for t in sorted(needed) if _leg_key_id(*t) not in keys]
    if missing:
        raise RuntimeError(
            f"Missing keys: {', '.join(missing)}\n"
            f"Available NIFTY expiries (first 8): {', '.join(sorted(available_expiries)[:8])}"
        )

    config = {
        "expiries": [FRONT_EXPIRY_A, BACK_EXPIRY_A, BACK_EXPIRY_B],
        "keys": keys,
        "contracts": meta,
    }
    CONFIG_FILE.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"\nResolved {len(meta)} contracts and saved {CONFIG_FILE.name}:")
    for cid in sorted(meta):
        info = meta[cid]
        print(f"  {cid} -> {info['instrument_key']} | {info['trading_symbol']} | lot_size={info['lot_size']}")
    return config


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"{CONFIG_FILE.name} not found. Run `python 2026-12-28/double_calendar_tracker.py --find-keys` first."
        )
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def fetch_ltps(
    access_token: str,
    config: dict[str, Any],
    only_cids: set[str] | None = None,
) -> tuple[float, dict[str, float]]:
    """Fetch spot + active double calendar contracts in ONE Upstox LTP call."""
    token_to_cid = {
        config["keys"][cid]: cid
        for cid in config["keys"]
        if only_cids is None or cid in only_cids
    }
    all_keys = [SPOT_KEY, *token_to_cid.keys()]

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    resp = requests.get(
        UPSTOX_LTP_URL,
        headers=headers,
        params={"instrument_key": ",".join(all_keys)},
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("status") != "success":
        raise RuntimeError(f"Unexpected Upstox API response: {payload}")

    by_token: dict[str, float] = {}
    for entry in payload.get("data", {}).values():
        token = entry.get("instrument_token")
        last_price = entry.get("last_price")
        if token is not None and last_price is not None:
            by_token[token] = float(last_price)

    if SPOT_KEY not in by_token:
        raise KeyError(f"Missing spot LTP for {SPOT_KEY}")

    contract_ltps: dict[str, float] = {}
    for token, cid in token_to_cid.items():
        if token in by_token:
            contract_ltps[cid] = by_token[token]

    return by_token[SPOT_KEY], contract_ltps


def load_or_create_entry(
    strategy: dict[str, Any],
    timestamp_ist: str,
    spot: float,
    leg_ltps: dict[str, float],
) -> tuple[dict[str, float], bool]:
    entry_file: Path = strategy["entry_file"]
    if entry_file.exists():
        saved = json.loads(entry_file.read_text(encoding="utf-8"))
        return {leg["id"]: float(saved["legs"][leg["id"]]) for leg in strategy["legs"]}, False

    entry_file.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "strategy": strategy["name"],
        "front_expiry": strategy["front_expiry"],
        "back_expiry": strategy["back_expiry"],
        "timestamp_ist": timestamp_ist,
        "spot": spot,
        "entry_charges_buffer": strategy["charges"],
        "legs": leg_ltps,
    }
    entry_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return dict(leg_ltps), True


def build_note(strategy: dict[str, Any], spot: float, is_entry: bool) -> str:
    notes: list[str] = []
    if is_entry:
        notes.append("ENTRY")
    if spot < strategy["tent_low"]:
        notes.append(f"ALERT: BELOW TENT (< {int(strategy['tent_low'])})")
    elif spot > strategy["tent_high"]:
        notes.append(f"ALERT: ABOVE TENT (> {int(strategy['tent_high'])})")
    else:
        notes.append("IN TENT")
    return " | ".join(notes)


def append_csv_row(csv_file: Path, columns: list[str], row: dict[str, Any]) -> None:
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    exists = csv_file.exists() and csv_file.stat().st_size > 0
    with csv_file.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


def run_snapshot(access_token: str, force: bool = False, dry_run: bool = False) -> None:
    config = load_config()
    now = datetime.now(IST)
    timestamp_ist = now.isoformat(timespec="seconds")

    if not force and not dry_run:
        if now.time() < MARKET_OPEN_TIME or now.time() > MARKET_CLOSE_TIME:
            print(f"[{timestamp_ist}] SKIPPED: Outside market hours (09:15-15:35 IST)")
            return

    today_iso = now.strftime("%Y-%m-%d")
    active_cids = {
        _leg_key_id(leg["expiry"], leg["strike"], leg["option_type"])
        for s in STRATEGIES
        if today_iso <= s["front_expiry"]
        for leg in s["legs"]
    }
    if not active_cids and not force:
        print(f"[{timestamp_ist}] SKIPPED: All double calendar strategies have expired.")
        return

    spot, contract_ltps = fetch_ltps(access_token, config, only_cids=active_cids or None)

    if dry_run:
        print(f"[{timestamp_ist}] DRY RUN OK | Spot={spot:.2f}")
        for s in STRATEGIES:
            missing = [
                _leg_key_id(leg["expiry"], leg["strike"], leg["option_type"])
                for leg in s["legs"]
                if _leg_key_id(leg["expiry"], leg["strike"], leg["option_type"]) not in contract_ltps
            ]
            if missing:
                print(f"  {s['name']:<30} | SKIPPED (missing LTPs: {', '.join(missing)})")
                continue
            net_debit = sum(
                leg["qty"] * contract_ltps[_leg_key_id(leg["expiry"], leg["strike"], leg["option_type"])]
                for leg in s["legs"]
            )
            print(f"  {s['name']:<30} | net_debit={net_debit:+.2f} | charges={s['charges']:.0f}")
            for leg in s["legs"]:
                cid = _leg_key_id(leg["expiry"], leg["strike"], leg["option_type"])
                print(f"      {leg['label']:<28} | {leg['expiry']} | LTP={contract_ltps[cid]:.2f}")
        print("No files written.")
        return

    summary_row: dict[str, Any] = {
        "timestamp_ist": timestamp_ist,
        "spot": f"{spot:.2f}",
    }
    net_results: list[tuple[float, str]] = []

    print(f"[{timestamp_ist}] Spot={spot:.2f}")
    for s in STRATEGIES:
        if today_iso > s["front_expiry"]:
            msg = f"EXPIRED ({s['front_expiry']})"
            summary_row[f"{s['name']}_gross"] = ""
            summary_row[f"{s['name']}_net"] = ""
            summary_row[f"{s['name']}_note"] = msg
            print(f"  {s['name']:<30} | SKIPPED: {msg}")
            continue

        missing = [
            _leg_key_id(leg["expiry"], leg["strike"], leg["option_type"])
            for leg in s["legs"]
            if _leg_key_id(leg["expiry"], leg["strike"], leg["option_type"]) not in contract_ltps
        ]
        if missing:
            msg = f"MISSING LTP ({', '.join(missing)})"
            summary_row[f"{s['name']}_gross"] = ""
            summary_row[f"{s['name']}_net"] = ""
            summary_row[f"{s['name']}_note"] = msg
            print(f"  {s['name']:<30} | SKIPPED: {msg}")
            continue

        leg_ltps = {
            leg["id"]: contract_ltps[_leg_key_id(leg["expiry"], leg["strike"], leg["option_type"])]
            for leg in s["legs"]
        }
        entry_prices, is_entry = load_or_create_entry(s, timestamp_ist, spot, leg_ltps)
        gross_pnl = sum((leg_ltps[leg["id"]] - entry_prices[leg["id"]]) * leg["qty"] for leg in s["legs"])
        net_pnl = gross_pnl - s["charges"]
        note = build_note(s, spot, is_entry)

        cols = ["timestamp_ist", "spot", "gross_pnl", "net_pnl", "note", *[leg["id"] for leg in s["legs"]]]
        row = {
            "timestamp_ist": timestamp_ist,
            "spot": f"{spot:.2f}",
            "gross_pnl": f"{gross_pnl:.2f}",
            "net_pnl": f"{net_pnl:.2f}",
            "note": note,
            **{leg["id"]: f"{leg_ltps[leg['id']]:.2f}" for leg in s["legs"]},
        }
        append_csv_row(s["log_file"], cols, row)

        summary_row[f"{s['name']}_gross"] = f"{gross_pnl:.2f}"
        summary_row[f"{s['name']}_net"] = f"{net_pnl:.2f}"
        summary_row[f"{s['name']}_note"] = note
        net_results.append((net_pnl, s["name"]))
        print(f"  {s['name']:<30} | Gross={gross_pnl:+8.2f} | Net={net_pnl:+8.2f} | {note}")

    if net_results:
        best_net, best_name = max(net_results, key=lambda x: x[0])
        summary_row["best_strategy"] = f"{best_name} ({best_net:+.2f})"
    else:
        summary_row["best_strategy"] = ""
    append_csv_row(SUMMARY_CSV_FILE, SUMMARY_COLUMNS, summary_row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Nifty 50 double calendar paper-trade tracker.")
    parser.add_argument("--find-keys", action="store_true", help="Resolve keys into double_calendar_keys.json.")
    parser.add_argument("--once", action="store_true", help="Log one snapshot and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print LTPs without writing files.")
    parser.add_argument("--force", action="store_true", help="Bypass IST market-hours guard.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.find_keys:
        find_and_save_keys()
        return

    access_token = os.environ["UPSTOX_ACCESS_TOKEN"]
    run_snapshot(access_token, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
