"""3-width Double Calendar tracker: live Actual vs. Black-76 Predicted P&L.

Created: 2026-12-30 (IST)
Isolated inside 2026-12-30/ so root and 2026-12-28/ trackers & CSV schemas stay untouched.

Strategies (Lot Size = 65, Short = 2027-01-05 15:30 IST, Long = 2027-01-12 15:30 IST,
RT Charges Buffer = Rs 230 per 4-leg strategy):
  1. dc_150 (±150 around 25,100) — 24950 PE / 25250 CE (05 JAN short, 12 JAN long)
  2. dc_200 (±200 around 25,100) — 24900 PE / 25300 CE (05 JAN short, 12 JAN long)
  3. dc_250 (±250 around 25,100) — 24850 PE / 25350 CE (05 JAN short, 12 JAN long)

Fetches Nifty 50 spot + all 12 option keys in ONE single Upstox v2 /market-quote/ltp call.
Auto-captures entry prices on the first live market-hours snapshot when
double_calendar_entry.json does not exist or has `"initialized": false`.
Black-76 (r = 0) uses Python stdlib math only (no scipy/numpy).
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, time as dtime, timedelta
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
SHORT_EXPIRY = "2027-01-05"
LONG_EXPIRY = "2027-01-12"
SHORT_EXPIRY_DT = datetime(2027, 1, 5, 15, 30, 0, tzinfo=IST)
LONG_EXPIRY_DT = datetime(2027, 1, 12, 15, 30, 0, tzinfo=IST)

LOT_SIZE = 65
RT_CHARGES_BUFFER = 230.0
BASE_IV = 0.135
CRUSH_IV = 0.120  # -1.5% IV crush benchmark

MARKET_OPEN_TIME = dtime(9, 15)
MARKET_CLOSE_TIME = dtime(15, 35)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "double_calendar_keys.json"
ENTRY_FILE = BASE_DIR / "double_calendar_entry.json"
LOG_CSV_FILE = BASE_DIR / "double_calendar_log.csv"

STRATEGIES: list[dict[str, Any]] = [
    {"name": "dc_150", "width": 150, "pe_strike": 24950, "ce_strike": 25250, "charges_rt": RT_CHARGES_BUFFER},
    {"name": "dc_200", "width": 200, "pe_strike": 24900, "ce_strike": 25300, "charges_rt": RT_CHARGES_BUFFER},
    {"name": "dc_250", "width": 250, "pe_strike": 24850, "ce_strike": 25350, "charges_rt": RT_CHARGES_BUFFER},
]

LOG_COLUMNS = [
    "timestamp_ist",
    "spot",
    "T_short_days",
    "T_long_days",
    *[
        col
        for s in STRATEGIES
        for col in (
            f"{s['name']}_actual_debit",
            f"{s['name']}_actual_net_pnl",
            f"{s['name']}_pred_flat_pnl",
            f"{s['name']}_pred_crush_pnl",
            f"{s['name']}_error_inr",
            f"{s['name']}_well_status",
        )
    ],
]


def norm_cdf(x: float) -> float:
    """Standard normal CDF using stdlib math.erf."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black76_price(forward: float, strike: float, t_years: float, iv: float, option_type: str) -> float:
    """Black-76 option price with r = 0 (undiscounted forward pricing)."""
    if t_years <= 0.0 or iv <= 0.0 or forward <= 0.0 or strike <= 0.0:
        return max(0.0, forward - strike) if option_type == "CE" else max(0.0, strike - forward)
    vol_sqrt_t = iv * math.sqrt(t_years)
    d1 = (math.log(forward / strike) + 0.5 * iv * iv * t_years) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    if option_type == "CE":
        return forward * norm_cdf(d1) - strike * norm_cdf(d2)
    return strike * norm_cdf(-d2) - forward * norm_cdf(-d1)


def calendar_model_debit(spot: float, pe_strike: int, ce_strike: int, t_short_yrs: float, t_long_yrs: float, iv: float) -> float:
    """Theoretical net debit (in pts) for one 4-leg pure Double Calendar."""
    pe_short = black76_price(spot, pe_strike, t_short_yrs, iv, "PE")
    pe_long = black76_price(spot, pe_strike, t_long_yrs, iv, "PE")
    ce_short = black76_price(spot, ce_strike, t_short_yrs, iv, "CE")
    ce_long = black76_price(spot, ce_strike, t_long_yrs, iv, "CE")
    return (pe_long - pe_short) + (ce_long - ce_short)


def times_to_expiry(now_ist: datetime) -> tuple[float, float, float, float]:
    """Return (T_short_days, T_short_yrs, T_long_days, T_long_yrs), floored at 0."""
    if now_ist.tzinfo is None:
        now_ist = now_ist.replace(tzinfo=IST)
    t_short_days = max(0.0, (SHORT_EXPIRY_DT - now_ist).total_seconds()) / 86400.0
    t_long_days = max(0.0, (LONG_EXPIRY_DT - now_ist).total_seconds()) / 86400.0
    return t_short_days, t_short_days / 365.0, t_long_days, t_long_days / 365.0


def _normalize_expiry(raw_expiry: Any) -> str:
    if raw_expiry is None:
        return ""
    if isinstance(raw_expiry, (int, float)):
        return datetime.fromtimestamp(raw_expiry / 1000.0, tz=IST).strftime("%Y-%m-%d")
    text = str(raw_expiry).strip()
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000.0, tz=IST).strftime("%Y-%m-%d")
    return text[:10]


def _cid(expiry: str, strike: int, opt_type: str) -> str:
    return f"{expiry}_{strike}_{opt_type}"


def _needed_contracts() -> list[tuple[str, int, str]]:
    triples: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int, str]] = set()
    for s in STRATEGIES:
        for exp in (SHORT_EXPIRY, LONG_EXPIRY):
            for strike, opt in ((s["pe_strike"], "PE"), (s["ce_strike"], "CE")):
                t = (exp, strike, opt)
                if t not in seen:
                    seen.add(t)
                    triples.append(t)
    return sorted(triples)


def find_and_save_keys() -> dict[str, Any]:
    """Download Upstox NSE master and resolve all 12 Double Calendar contracts."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))

    needed = set(_needed_contracts())
    keys: dict[str, str] = {}
    contracts: dict[str, dict[str, Any]] = {}

    for inst in instruments:
        if (
            inst.get("segment") != "NSE_FO"
            or inst.get("name") != "NIFTY"
            or inst.get("instrument_type") not in ("CE", "PE")
            or inst.get("strike_price") is None
        ):
            continue
        expiry = _normalize_expiry(inst.get("expiry"))
        triple = (expiry, int(round(float(inst["strike_price"]))), inst["instrument_type"])
        if triple in needed:
            cid = _cid(*triple)
            keys[cid] = inst["instrument_key"]
            contracts[cid] = {
                "instrument_key": inst["instrument_key"],
                "trading_symbol": inst.get("trading_symbol"),
                "lot_size": inst.get("lot_size"),
                "expiry": expiry,
            }

    missing = [_cid(*t) for t in sorted(needed) if _cid(*t) not in keys]
    if missing:
        raise RuntimeError(f"Missing instrument keys: {', '.join(missing)}")

    config = {
        "short_expiry": SHORT_EXPIRY,
        "long_expiry": LONG_EXPIRY,
        "keys": keys,
        "contracts": contracts,
    }
    CONFIG_FILE.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"\nResolved {len(contracts)} contracts and saved {CONFIG_FILE.name}:")
    for cid in sorted(contracts):
        info = contracts[cid]
        print(f"  {cid} -> {info['instrument_key']} | {info['trading_symbol']} | lot_size={info['lot_size']}")
    return config


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"{CONFIG_FILE.name} not found. Run `python 2026-12-30/double_calendar_tracker.py --find-keys` first."
        )
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def fetch_ltps(access_token: str, config: dict[str, Any]) -> tuple[float, dict[str, float]]:
    """Fetch Nifty 50 spot + all 12 option LTPs in ONE Upstox v2 LTP API call."""
    token_to_cid = {config["keys"][cid]: cid for cid in config["keys"]}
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
        if token not in by_token:
            raise KeyError(f"Missing LTP for {cid} ({token})")
        contract_ltps[cid] = by_token[token]

    return by_token[SPOT_KEY], contract_ltps


def _strategy_leg_ltps(s: dict[str, Any], contract_ltps: dict[str, float]) -> dict[str, float]:
    return {
        "pe_short": contract_ltps[_cid(SHORT_EXPIRY, s["pe_strike"], "PE")],
        "pe_long": contract_ltps[_cid(LONG_EXPIRY, s["pe_strike"], "PE")],
        "ce_short": contract_ltps[_cid(SHORT_EXPIRY, s["ce_strike"], "CE")],
        "ce_long": contract_ltps[_cid(LONG_EXPIRY, s["ce_strike"], "CE")],
    }


def _net_debit_from_legs(legs: dict[str, float]) -> float:
    return (legs["pe_long"] - legs["pe_short"]) + (legs["ce_long"] - legs["ce_short"])


def load_or_capture_entry(
    now_ist: datetime,
    spot: float,
    contract_ltps: dict[str, float],
    save: bool = True,
) -> tuple[dict[str, Any], bool]:
    """Load initialized entry JSON, or auto-capture from current live snapshot."""
    if ENTRY_FILE.exists():
        saved = json.loads(ENTRY_FILE.read_text(encoding="utf-8"))
        if saved.get("initialized") is True and saved.get("strategies"):
            return saved, False

    strategies_entry: dict[str, Any] = {}
    for s in STRATEGIES:
        legs = _strategy_leg_ltps(s, contract_ltps)
        debit = _net_debit_from_legs(legs)
        strategies_entry[s["name"]] = {
            "width": s["width"],
            "pe_strike": s["pe_strike"],
            "ce_strike": s["ce_strike"],
            "charges_rt": s["charges_rt"],
            "legs": {k: round(v, 2) for k, v in legs.items()},
            "entry_debit": round(debit, 2),
        }

    record: dict[str, Any] = {
        "initialized": True,
        "timestamp_ist": now_ist.isoformat(timespec="seconds"),
        "spot": round(spot, 2),
        "short_expiry": SHORT_EXPIRY,
        "short_expiry_ist": SHORT_EXPIRY_DT.isoformat(),
        "long_expiry": LONG_EXPIRY,
        "long_expiry_ist": LONG_EXPIRY_DT.isoformat(),
        "lot_size": LOT_SIZE,
        "round_trip_charges": RT_CHARGES_BUFFER,
        "base_iv": BASE_IV,
        "crush_iv": CRUSH_IV,
        "strategies": strategies_entry,
    }
    if save:
        ENTRY_FILE.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record, True


def well_status(spot: float, pe_strike: int, ce_strike: int) -> str:
    if spot < pe_strike:
        return f"BELOW (< {pe_strike})"
    if spot > ce_strike:
        return f"ABOVE (> {ce_strike})"
    return "IN WELL"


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
    now_ist = datetime.now(IST)
    timestamp_ist = now_ist.isoformat(timespec="seconds")

    if not force and not dry_run:
        if now_ist > SHORT_EXPIRY_DT + timedelta(minutes=5):
            print(f"[{timestamp_ist}] SKIPPED: Short expiry {SHORT_EXPIRY} 15:35 IST has passed.")
            return
        if now_ist.time() < MARKET_OPEN_TIME or now_ist.time() > MARKET_CLOSE_TIME:
            print(f"[{timestamp_ist}] SKIPPED: Outside market hours (09:15-15:35 IST)")
            return

    spot, contract_ltps = fetch_ltps(access_token, config)
    entry_data, captured_now = load_or_capture_entry(
        now_ist,
        spot,
        contract_ltps,
        save=not dry_run,
    )

    t_short_days, t_short_yrs, t_long_days, t_long_yrs = times_to_expiry(now_ist)
    entry_dt = datetime.fromisoformat(entry_data["timestamp_ist"])
    entry_spot = float(entry_data["spot"])
    _, t_entry_short_yrs, _, t_entry_long_yrs = times_to_expiry(entry_dt)
    row: dict[str, Any] = {
        "timestamp_ist": timestamp_ist,
        "spot": f"{spot:.2f}",
        "T_short_days": f"{t_short_days:.6f}",
        "T_long_days": f"{t_long_days:.6f}",
    }

    entry_tag = " [AUTO-ENTRY CAPTURED]" if (captured_now and not dry_run) else (" [ENTRY PREVIEW]" if captured_now else "")
    print(
        f"[{timestamp_ist}] Spot={spot:.2f} | T_short={t_short_days:.4f}d | T_long={t_long_days:.4f}d"
        f" | BaseIV={BASE_IV * 100:.1f}% CrushIV={CRUSH_IV * 100:.1f}% (delta-anchored){entry_tag}"
    )

    for s in STRATEGIES:
        name = s["name"]
        legs = _strategy_leg_ltps(s, contract_ltps)
        actual_debit = _net_debit_from_legs(legs)
        entry_debit = float(entry_data["strategies"][name]["entry_debit"])
        charges = float(entry_data["strategies"][name].get("charges_rt", RT_CHARGES_BUFFER))

        b76_entry_val = calendar_model_debit(
            entry_spot, s["pe_strike"], s["ce_strike"], t_entry_short_yrs, t_entry_long_yrs, BASE_IV
        )
        pred_flat_val = calendar_model_debit(spot, s["pe_strike"], s["ce_strike"], t_short_yrs, t_long_yrs, BASE_IV)
        pred_crush_val = calendar_model_debit(spot, s["pe_strike"], s["ce_strike"], t_short_yrs, t_long_yrs, CRUSH_IV)

        actual_net_pnl = (actual_debit - entry_debit) * LOT_SIZE - charges
        pred_flat_pnl = (pred_flat_val - b76_entry_val) * LOT_SIZE - charges
        pred_crush_pnl = (pred_crush_val - b76_entry_val) * LOT_SIZE - charges
        error_inr = actual_net_pnl - pred_flat_pnl
        status = well_status(spot, s["pe_strike"], s["ce_strike"])

        row[f"{name}_actual_debit"] = f"{actual_debit:.2f}"
        row[f"{name}_actual_net_pnl"] = f"{actual_net_pnl:.2f}"
        row[f"{name}_pred_flat_pnl"] = f"{pred_flat_pnl:.2f}"
        row[f"{name}_pred_crush_pnl"] = f"{pred_crush_pnl:.2f}"
        row[f"{name}_error_inr"] = f"{error_inr:.2f}"
        row[f"{name}_well_status"] = status

        print(
            f"  {name:<6} (±{s['width']}) | Entry={entry_debit:6.2f} Cur={actual_debit:6.2f}"
            f" | Act={actual_net_pnl:+8.2f} Flat={pred_flat_pnl:+8.2f} Crush={pred_crush_pnl:+8.2f}"
            f" | Err={error_inr:+7.2f} | {status}"
        )

    if dry_run:
        print("DRY RUN OK — no files written.")
        return

    append_csv_row(LOG_CSV_FILE, LOG_COLUMNS, row)
    print(f"Appended snapshot to {LOG_CSV_FILE.name}.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="NIFTY 05 JAN / 12 JAN Double Calendar tracker (Actual vs. Black-76)."
    )
    parser.add_argument(
        "--find-keys",
        action="store_true",
        help="Resolve all 12 option instrument keys into double_calendar_keys.json.",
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
        help="Bypass IST market-hours / expiry guard.",
    )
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
