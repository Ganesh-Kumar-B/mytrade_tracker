"""Bear Call Spread validation tracker: live Actual vs. Black-76 Predicted P&L.

Created: 2026-12-30 (IST)
Isolated inside 2026-12-30/ so root and 2026-12-28/ trackers & CSV schemas stay untouched.

Strategies (NIFTY 05 JAN 27, Lot Size = 65, RT Charges Buffer = Rs 115 each, Base IV = 12.5%):
  1. 50spread  — SELL 25550 CE (61.30) / BUY 25600 CE (48.95) -> Entry Credit 12.35 pts
  2. 100spread — SELL 25650 CE (36.75) / BUY 25750 CE (22.80) -> Entry Credit 13.95 pts

Fetches Nifty 50 spot + all 4 option LTPs in ONE single Upstox v2 LTP call.
Black-76 (r = 0) is implemented with Python stdlib math only (no scipy/numpy).
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, time as dtime
import gzip
import json
import math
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
TARGET_EXPIRY = "2027-01-05"
EXPIRY_DT = datetime(2027, 1, 5, 15, 30, 0, tzinfo=IST)
LOT_SIZE = 65
RT_CHARGES_BUFFER = 115.0
BASE_IV = 0.125

MARKET_OPEN_TIME = dtime(9, 15)
MARKET_CLOSE_TIME = dtime(15, 35)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "instrument_keys.json"
ENTRY_FILE = BASE_DIR / "entry_prices.json"
SUMMARY_CSV_FILE = BASE_DIR / "summary_log.csv"

STRATEGIES: list[dict[str, Any]] = [
    {
        "name": "50spread",
        "sell_strike": 25550,
        "buy_strike": 25600,
        "option_type": "CE",
        "default_entry": {
            "timestamp_ist": "2026-12-30T11:30:00+05:30",
            "spot": 25260.00,
            "sell_ltp": 61.30,
            "buy_ltp": 48.95,
            "entry_credit": 12.35,
            "charges_rt": RT_CHARGES_BUFFER,
            "base_iv": BASE_IV,
        },
    },
    {
        "name": "100spread",
        "sell_strike": 25650,
        "buy_strike": 25750,
        "option_type": "CE",
        "default_entry": {
            "timestamp_ist": "2026-12-30T11:58:00+05:30",
            "spot": 25260.00,
            "sell_ltp": 36.75,
            "buy_ltp": 22.80,
            "entry_credit": 13.95,
            "charges_rt": RT_CHARGES_BUFFER,
            "base_iv": BASE_IV,
        },
    },
]

SUMMARY_COLUMNS = [
    "timestamp_ist",
    "spot",
    "T_days",
    *[
        col
        for s in STRATEGIES
        for col in (
            f"{s['name']}_sell_ltp",
            f"{s['name']}_buy_ltp",
            f"{s['name']}_actual_pts",
            f"{s['name']}_pred_pts",
            f"{s['name']}_error_pts",
            f"{s['name']}_actual_net_pnl",
            f"{s['name']}_pred_net_pnl",
            f"{s['name']}_error_inr",
            f"{s['name']}_mae_inr",
        )
    ],
]


def norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function using stdlib math.erf."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black76_call(forward: float, strike: float, t_years: float, iv: float) -> float:
    """Black-76 call price with r = 0 (undiscounted forward option pricing)."""
    if t_years <= 0.0 or iv <= 0.0 or forward <= 0.0 or strike <= 0.0:
        return max(0.0, forward - strike)
    vol_sqrt_t = iv * math.sqrt(t_years)
    d1 = (math.log(forward / strike) + 0.5 * iv * iv * t_years) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    return forward * norm_cdf(d1) - strike * norm_cdf(d2)


def time_to_expiry(now_ist: datetime) -> tuple[float, float]:
    """Return (T_days, T_years) until 2027-01-05 15:30:00 IST, floored at 0."""
    if now_ist.tzinfo is None:
        now_ist = now_ist.replace(tzinfo=IST)
    t_seconds = max(0.0, (EXPIRY_DT - now_ist).total_seconds())
    t_days = t_seconds / 86400.0
    t_years = t_days / 365.0
    return t_days, t_years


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
        pairs.add((s["sell_strike"], s["option_type"]))
        pairs.add((s["buy_strike"], s["option_type"]))
    return sorted(pairs)


def find_and_save_keys(target_expiry: str = TARGET_EXPIRY) -> dict[str, Any]:
    """Download Upstox NSE instrument master, resolve 05 JAN 27 CE keys, and save JSON."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))

    needed = set(_needed_pairs())
    keys: dict[str, str] = {}
    meta: dict[str, dict[str, Any]] = {}

    for inst in instruments:
        if (
            inst.get("segment") != "NSE_FO"
            or inst.get("name") != "NIFTY"
            or inst.get("instrument_type") not in ("CE", "PE")
            or inst.get("strike_price") is None
        ):
            continue
        if _normalize_expiry(inst.get("expiry")) != target_expiry:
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

    missing = [f"{strike}_{opt}" for strike, opt in sorted(needed) if f"{strike}_{opt}" not in keys]
    if missing:
        raise RuntimeError(f"Missing keys for expiry {target_expiry}: {', '.join(missing)}")

    config = {"expiry": target_expiry, "keys": keys, "contracts": meta}
    CONFIG_FILE.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"\nResolved NIFTY expiry {target_expiry} and saved {CONFIG_FILE.name}:")
    for label in sorted(meta):
        info = meta[label]
        print(f"  {label} -> {info['instrument_key']} | {info['trading_symbol']} | lot_size={info['lot_size']}")
    return config


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"{CONFIG_FILE.name} not found. Run `python 2026-12-30/spread_validation_tracker.py --find-keys` first."
        )
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def load_entries() -> dict[str, dict[str, Any]]:
    if ENTRY_FILE.exists():
        data = json.loads(ENTRY_FILE.read_text(encoding="utf-8"))
        return data.get("strategies", data)

    defaults = {
        "expiry": TARGET_EXPIRY,
        "expiry_ist": EXPIRY_DT.isoformat(),
        "lot_size": LOT_SIZE,
        "round_trip_charges": RT_CHARGES_BUFFER,
        "base_iv": BASE_IV,
        "strategies": {s["name"]: s["default_entry"] for s in STRATEGIES},
    }
    ENTRY_FILE.write_text(json.dumps(defaults, indent=2) + "\n", encoding="utf-8")
    return defaults["strategies"]


def fetch_ltps(access_token: str, config: dict[str, Any]) -> tuple[float, dict[tuple[int, str], float]]:
    """Fetch Nifty 50 spot + all 4 option LTPs in ONE Upstox v2 LTP API call."""
    pairs = _needed_pairs()
    token_to_pair = {config["keys"][f"{s}_{t}"]: (s, t) for s, t in pairs}
    keys = [SPOT_KEY, *token_to_pair.keys()]

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {access_token}",
    }
    resp = requests.get(
        UPSTOX_LTP_URL,
        headers=headers,
        params={"instrument_key": ",".join(keys)},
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

    option_ltps: dict[tuple[int, str], float] = {}
    for token, pair in token_to_pair.items():
        if token not in by_token:
            raise KeyError(f"Missing LTP for {pair[0]} {pair[1]} ({token})")
        option_ltps[pair] = by_token[token]

    return by_token[SPOT_KEY], option_ltps


def load_existing_abs_errors(csv_file: Path) -> dict[str, list[float]]:
    errors: dict[str, list[float]] = {s["name"]: [] for s in STRATEGIES}
    if not csv_file.exists() or csv_file.stat().st_size == 0:
        return errors
    with csv_file.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            for s in STRATEGIES:
                raw = row.get(f"{s['name']}_error_inr", "")
                if raw not in ("", None):
                    errors[s["name"]].append(abs(float(raw)))
    return errors


def evaluate_snapshot(
    now_ist: datetime,
    spot: float,
    ltps: dict[tuple[int, str], float],
    entries: dict[str, dict[str, Any]],
    prior_abs_errors: dict[str, list[float]],
    base_iv: float = BASE_IV,
) -> tuple[dict[str, Any], list[str]]:
    """Compute Black-76 predictions, P&L, errors, and running MAE for one snapshot."""
    t_days, t_years = time_to_expiry(now_ist)
    timestamp_ist = now_ist.isoformat(timespec="seconds")

    row: dict[str, Any] = {
        "timestamp_ist": timestamp_ist,
        "spot": f"{spot:.2f}",
        "T_days": f"{t_days:.6f}",
    }
    lines: list[str] = [f"[{timestamp_ist}] Spot={spot:.2f} | T={t_days:.4f}d | IV={base_iv * 100:.1f}% (delta-anchored)"]

    # Common baseline timestamp (row 1 of summary_log.csv: 2026-12-30T11:30:00+05:30 @ 25260.00)
    # so both strategies start at exact -115.00 net P&L (error = 0.00) on entry.
    anchor_dt = datetime.fromisoformat(entries["50spread"]["timestamp_ist"])
    _, t_anchor_yrs = time_to_expiry(anchor_dt)

    for s in STRATEGIES:
        name = s["name"]
        entry_cfg = entries[name]
        entry_credit = float(entry_cfg["entry_credit"])
        entry_spot = float(entry_cfg["spot"])
        charges_rt = float(entry_cfg.get("charges_rt", RT_CHARGES_BUFFER))

        sell_ltp = ltps[(s["sell_strike"], s["option_type"])]
        buy_ltp = ltps[(s["buy_strike"], s["option_type"])]
        actual_spread_pts = sell_ltp - buy_ltp

        b76_entry_pts = (
            black76_call(entry_spot, s["sell_strike"], t_anchor_yrs, base_iv)
            - black76_call(entry_spot, s["buy_strike"], t_anchor_yrs, base_iv)
        )
        pred_sell = black76_call(spot, s["sell_strike"], t_years, base_iv)
        pred_buy = black76_call(spot, s["buy_strike"], t_years, base_iv)
        pred_spread_pts = pred_sell - pred_buy

        error_pts = actual_spread_pts - pred_spread_pts
        actual_net_pnl = (entry_credit - actual_spread_pts) * LOT_SIZE - charges_rt
        pred_net_pnl = (b76_entry_pts - pred_spread_pts) * LOT_SIZE - charges_rt
        error_inr = actual_net_pnl - pred_net_pnl

        prior_abs_errors[name].append(abs(error_inr))
        mae_inr = sum(prior_abs_errors[name]) / len(prior_abs_errors[name])

        row[f"{name}_sell_ltp"] = f"{sell_ltp:.2f}"
        row[f"{name}_buy_ltp"] = f"{buy_ltp:.2f}"
        row[f"{name}_actual_pts"] = f"{actual_spread_pts:.2f}"
        row[f"{name}_pred_pts"] = f"{pred_spread_pts:.2f}"
        row[f"{name}_error_pts"] = f"{error_pts:.2f}"
        row[f"{name}_actual_net_pnl"] = f"{actual_net_pnl:.2f}"
        row[f"{name}_pred_net_pnl"] = f"{pred_net_pnl:.2f}"
        row[f"{name}_error_inr"] = f"{error_inr:.2f}"
        row[f"{name}_mae_inr"] = f"{mae_inr:.2f}"

        lines.append(
            f"  {name:<9} | Act={actual_spread_pts:5.2f} Pred={pred_spread_pts:5.2f} Err={error_pts:+5.2f} pts"
            f" | ActPnL={actual_net_pnl:+8.2f} PredPnL={pred_net_pnl:+8.2f}"
            f" ErrINR={error_inr:+7.2f} MAE={mae_inr:6.2f}"
        )

    return row, lines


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
    entries = load_entries()
    now_ist = datetime.now(IST)
    timestamp_ist = now_ist.isoformat(timespec="seconds")

    if not force and not dry_run:
        if now_ist.time() < MARKET_OPEN_TIME or now_ist.time() > MARKET_CLOSE_TIME:
            print(f"[{timestamp_ist}] SKIPPED: Outside market hours (09:15-15:35 IST)")
            return

    spot, option_ltps = fetch_ltps(access_token, config)
    prior_abs_errors = load_existing_abs_errors(SUMMARY_CSV_FILE)
    row, lines = evaluate_snapshot(now_ist, spot, option_ltps, entries, prior_abs_errors)

    for line in lines:
        print(line)

    if dry_run:
        print("DRY RUN OK — no files written.")
        return

    append_csv_row(SUMMARY_CSV_FILE, SUMMARY_COLUMNS, row)
    print(f"Appended snapshot to {SUMMARY_CSV_FILE.name}.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="NIFTY 05 JAN 27 Bear Call Spread validation tracker (Actual vs. Black-76)."
    )
    parser.add_argument(
        "--find-keys",
        action="store_true",
        help="Resolve NIFTY 05 JAN 27 CE instrument keys into instrument_keys.json.",
    )
    parser.add_argument("--once", action="store_true", help="Fetch and log one snapshot, then exit.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch LTPs and print Black-76 comparison without writing files.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass the 09:15-15:35 IST market-hours guard.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.find_keys:
        find_and_save_keys(target_expiry=TARGET_EXPIRY)
        return

    access_token = os.environ["UPSTOX_ACCESS_TOKEN"]
    run_snapshot(access_token, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
