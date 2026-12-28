"""Standalone paper-trade tracker for 2-leg far-OTM Nifty 50 credit spreads.

Created: 2026-12-28 (IST)
Isolated from the root 29 DEC 26 tracker so tomorrow's expiry run stays untouched.

Strategies (lot size 65, 50-pt wing, Rs 52 entry charges buffer each):
  1. bull_put_spread_25100  — BUY 65 x 25050 PE / SELL 65 x 25100 PE
  2. bear_call_spread_25600 — BUY 65 x 25650 CE / SELL 65 x 25600 CE

Automatically resolves the next Nifty weekly expiry strictly after 2026-12-29
(or pass --expiry YYYY-MM-DD) from Upstox's public NSE instrument master.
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
DEFAULT_AFTER_EXPIRY = "2026-12-29"
MARKET_OPEN_TIME = dtime(9, 15)
MARKET_CLOSE_TIME = dtime(15, 35)

BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "logs"
CONFIG_FILE = BASE_DIR / "instrument_keys.json"
SUMMARY_CSV_FILE = BASE_DIR / "summary_log.csv"

STRATEGIES: list[dict[str, Any]] = [
    {
        "name": "bull_put_spread_25100",
        "charges": 52.0,
        "entry_file": LOGS_DIR / "bull_put_spread_25100_entry.json",
        "log_file": LOGS_DIR / "bull_put_spread_25100_log.csv",
        "legs": [
            {"id": "pe_25050_buy", "label": "BUY 65 x 25050 PE", "strike": 25050, "option_type": "PE", "qty": 65},
            {"id": "pe_25100_sell", "label": "SELL 65 x 25100 PE", "strike": 25100, "option_type": "PE", "qty": -65},
        ],
        "downside_stop": 25100.0,
    },
    {
        "name": "bear_call_spread_25600",
        "charges": 52.0,
        "entry_file": LOGS_DIR / "bear_call_spread_25600_entry.json",
        "log_file": LOGS_DIR / "bear_call_spread_25600_log.csv",
        "legs": [
            {"id": "ce_25650_buy", "label": "BUY 65 x 25650 CE", "strike": 25650, "option_type": "CE", "qty": 65},
            {"id": "ce_25600_sell", "label": "SELL 65 x 25600 CE", "strike": 25600, "option_type": "CE", "qty": -65},
        ],
        "upside_stop": 25600.0,
    },
]

SUMMARY_COLUMNS = [
    "timestamp_ist",
    "spot",
    "expiry",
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


def _needed_pairs() -> list[tuple[int, str]]:
    pairs: set[tuple[int, str]] = set()
    for s in STRATEGIES:
        for leg in s["legs"]:
            pairs.add((leg["strike"], leg["option_type"]))
    return sorted(pairs)


def find_and_save_keys(target_expiry: str | None = None) -> dict[str, Any]:
    """Download NSE instrument master, resolve next weekly expiry keys, and save JSON."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))

    nifty_opts = [
        inst
        for inst in instruments
        if inst.get("segment") == "NSE_FO"
        and inst.get("name") == "NIFTY"
        and inst.get("instrument_type") in ("CE", "PE")
        and inst.get("strike_price") is not None
    ]

    expiries = sorted({_normalize_expiry(inst.get("expiry")) for inst in nifty_opts if inst.get("expiry")})
    if target_expiry:
        expiry = target_expiry
    else:
        future = [e for e in expiries if e > DEFAULT_AFTER_EXPIRY]
        if not future:
            raise RuntimeError(f"No NIFTY expiry found after {DEFAULT_AFTER_EXPIRY}")
        expiry = future[0]

    needed = set(_needed_pairs())
    keys: dict[str, str] = {}
    meta: dict[str, dict[str, Any]] = {}

    for inst in nifty_opts:
        if _normalize_expiry(inst.get("expiry")) != expiry:
            continue
        pair = (int(round(float(inst["strike_price"]))), inst["instrument_type"])
        if pair in needed:
            label = f"{pair[0]}_{pair[1]}"
            keys[label] = inst["instrument_key"]
            meta[label] = {
                "instrument_key": inst["instrument_key"],
                "trading_symbol": inst.get("trading_symbol"),
                "lot_size": inst.get("lot_size"),
            }

    missing = [f"{s}_{t}" for s, t in sorted(needed) if f"{s}_{t}" not in keys]
    if missing:
        raise RuntimeError(f"Missing keys for expiry {expiry}: {', '.join(missing)}")

    config = {"expiry": expiry, "keys": keys, "contracts": meta}
    CONFIG_FILE.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"\nResolved NIFTY expiry {expiry} and saved {CONFIG_FILE.name}:")
    for label in sorted(meta):
        info = meta[label]
        print(f"  {label} -> {info['instrument_key']} | {info['trading_symbol']} | lot_size={info['lot_size']}")
    return config


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"{CONFIG_FILE.name} not found. Run `python 2026-12-28/credit_spread_tracker.py --find-keys` first."
        )
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def fetch_ltps(access_token: str, config: dict[str, Any]) -> tuple[float, dict[tuple[int, str], float]]:
    pairs = _needed_pairs()
    token_to_pair = {config["keys"][f"{s}_{t}"]: (s, t) for s, t in pairs}
    keys = [SPOT_KEY, *token_to_pair.keys()]

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    resp = requests.get(UPSTOX_LTP_URL, headers=headers, params={"instrument_key": ",".join(keys)}, timeout=30)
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

    option_ltps: dict[tuple[int, str], float] = {}
    for token, pair in token_to_pair.items():
        if token not in by_token:
            raise KeyError(f"Missing LTP for {pair[0]} {pair[1]} ({token})")
        option_ltps[pair] = by_token[token]

    return by_token[SPOT_KEY], option_ltps


def load_or_create_entry(
    strategy: dict[str, Any],
    timestamp_ist: str,
    expiry: str,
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
        "expiry": expiry,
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
    if "upside_stop" in strategy and spot >= strategy["upside_stop"]:
        notes.append(f"ALERT: STOP ZONE (>= {int(strategy['upside_stop'])})")
    elif "downside_stop" in strategy and spot <= strategy["downside_stop"]:
        notes.append(f"ALERT: STOP ZONE (<= {int(strategy['downside_stop'])})")
    else:
        notes.append("SAFE")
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

    spot, option_ltps = fetch_ltps(access_token, config)
    expiry = config["expiry"]

    if dry_run:
        print(f"[{timestamp_ist}] DRY RUN OK | Expiry={expiry} | Spot={spot:.2f}")
        for s in STRATEGIES:
            net_credit = sum(
                -leg["qty"] * option_ltps[(leg["strike"], leg["option_type"])]
                for leg in s["legs"]
            )
            print(f"  {s['name']:<24} | credit={net_credit:+.2f} | max_loss_est={net_credit - 50*65:+.2f} | charges={s['charges']:.0f}")
            for leg in s["legs"]:
                print(f"      {leg['label']:<22} | LTP={option_ltps[(leg['strike'], leg['option_type'])]:.2f}")
        print("No files written.")
        return

    summary_row: dict[str, Any] = {
        "timestamp_ist": timestamp_ist,
        "spot": f"{spot:.2f}",
        "expiry": expiry,
    }
    net_results: list[tuple[float, str]] = []

    print(f"[{timestamp_ist}] Expiry={expiry} | Spot={spot:.2f}")
    for s in STRATEGIES:
        leg_ltps = {leg["id"]: option_ltps[(leg["strike"], leg["option_type"])] for leg in s["legs"]}
        entry_prices, is_entry = load_or_create_entry(s, timestamp_ist, expiry, spot, leg_ltps)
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
        print(f"  {s['name']:<24} | Gross={gross_pnl:+8.2f} | Net={net_pnl:+8.2f} | {note}")

    best_net, best_name = max(net_results, key=lambda x: x[0])
    summary_row["best_strategy"] = f"{best_name} ({best_net:+.2f})"
    append_csv_row(SUMMARY_CSV_FILE, SUMMARY_COLUMNS, summary_row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Far-OTM 2-leg Nifty 50 credit spread paper tracker.")
    parser.add_argument("--find-keys", action="store_true", help="Resolve next weekly expiry keys into instrument_keys.json.")
    parser.add_argument("--expiry", type=str, default=None, help="Optional explicit YYYY-MM-DD expiry for --find-keys.")
    parser.add_argument("--once", action="store_true", help="Log one snapshot and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print LTPs without writing files.")
    parser.add_argument("--force", action="store_true", help="Bypass IST market-hours guard.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.find_keys:
        find_and_save_keys(target_expiry=args.expiry)
        return

    access_token = os.environ["UPSTOX_ACCESS_TOKEN"]
    run_snapshot(access_token, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
