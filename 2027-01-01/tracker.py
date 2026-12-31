"""Self-contained intraday paper-trade tracker for 2027-01-01 (NIFTY 05 JAN 27).

Tracks:
  - iron_condor: SELL 25600 CE + BUY 25700 CE + SELL 25000 PE + BUY 24900 PE
  - bear_call:   SELL 25600 CE + BUY 25700 CE
  - bull_put:    SELL 25000 PE + BUY 24900 PE

Lifecycle (Asia/Kolkata):
  - PENDING (< 2027-01-01 09:30 IST): Do not lock entry prices or write snapshots.
  - OPEN    (09:30 - 15:15 IST): Lock first live tick at/after 09:30 as entry, append 10-min snapshots.
  - CLOSED  (>= 2027-01-01 15:15 IST): Lock final exit snapshot, flip status to CLOSED, stop modifying files.

CLI: --find-keys | --once | --dry-run | --force
"""

from __future__ import annotations

import argparse
from datetime import datetime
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
EXPIRY_DATE = "2027-01-05"
EXPIRY_DT = datetime(2027, 1, 5, 15, 30, 0, tzinfo=IST)
ENTRY_DT = datetime(2027, 1, 1, 9, 30, 0, tzinfo=IST)
EXIT_DT = datetime(2027, 1, 1, 15, 15, 0, tzinfo=IST)
ENTRY_COHORTS: list[tuple[str, datetime]] = [
    ("09:30", datetime(2027, 1, 1, 9, 30, 0, tzinfo=IST)),
    ("10:00", datetime(2027, 1, 1, 10, 0, 0, tzinfo=IST)),
    ("10:30", datetime(2027, 1, 1, 10, 30, 0, tzinfo=IST)),
]

LOT_SIZE = 65
BASE_LOTS = 1
PREVIEW_SPOT = 25310.0
PREVIEW_IV = 0.134
PREVIEW_T_DAYS = 4.0

TARGET_NET_INR = 250.0
TARGET_BAND_LOW = 200.0
TARGET_BAND_HIGH = 300.0
SL_GROSS_INR = -450.0
MARGIN_LIMIT_INR = 155000.0
EST_MARGIN_PER_LOT = {
    "iron_condor": 40000.0,
    "bear_call": 35500.0,
    "bull_put": 35500.0,
}

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "state.json"
SNAPSHOTS_FILE = BASE_DIR / "snapshots.json"

LEGS: list[dict[str, Any]] = [
    {"id": "ce_25600_sell", "strike": 25600, "option_type": "CE", "side": "SELL", "qty_sign": -1},
    {"id": "ce_25700_buy", "strike": 25700, "option_type": "CE", "side": "BUY", "qty_sign": 1},
    {"id": "pe_25000_sell", "strike": 25000, "option_type": "PE", "side": "SELL", "qty_sign": -1},
    {"id": "pe_24900_buy", "strike": 24900, "option_type": "PE", "side": "BUY", "qty_sign": 1},
]

STRATEGIES: dict[str, list[str]] = {
    "iron_condor": ["ce_25600_sell", "ce_25700_buy", "pe_25000_sell", "pe_24900_buy"],
    "bear_call": ["ce_25600_sell", "ce_25700_buy"],
    "bull_put": ["pe_25000_sell", "pe_24900_buy"],
}

LEG_BY_ID = {leg["id"]: leg for leg in LEGS}


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black76_price(forward: float, strike: float, t_years: float, iv: float, opt_type: str) -> float:
    """Black-76 option price with r = 0 (stdlib math only)."""
    if t_years <= 0.0 or iv <= 0.0 or forward <= 0.0 or strike <= 0.0:
        return max(0.0, forward - strike) if opt_type == "CE" else max(0.0, strike - forward)
    vol_sqrt_t = iv * math.sqrt(t_years)
    d1 = (math.log(forward / strike) + 0.5 * iv * iv * t_years) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    if opt_type == "CE":
        return forward * norm_cdf(d1) - strike * norm_cdf(d2)
    return strike * norm_cdf(-d2) - forward * norm_cdf(-d1)


def t_years_to_expiry(now_ist: datetime) -> tuple[float, float]:
    if now_ist.tzinfo is None:
        now_ist = now_ist.replace(tzinfo=IST)
    t_days = max(0.0, (EXPIRY_DT - now_ist).total_seconds()) / 86400.0
    return t_days, t_days / 365.0


def compute_charges(
    leg_ids: list[str],
    entry_prices: dict[str, float],
    exit_prices: dict[str, float],
    lots: int = BASE_LOTS,
) -> dict[str, float]:
    """Exact dynamic Upstox NSE options round-trip charges."""
    qty = lots * LOT_SIZE
    num_orders = 2 * len(leg_ids)
    brokerage = 20.0 * num_orders
    buy_turnover = 0.0
    sell_turnover = 0.0

    for lid in leg_ids:
        leg = LEG_BY_ID[lid]
        e_val = float(entry_prices[lid]) * qty
        x_val = float(exit_prices[lid]) * qty
        if leg["side"] == "BUY":
            buy_turnover += e_val
            sell_turnover += x_val
        else:
            sell_turnover += e_val
            buy_turnover += x_val

    total_turnover = buy_turnover + sell_turnover
    stt = 0.0015 * sell_turnover
    nse_fee = 0.0003553 * total_turnover
    sebi_fee = 0.000001 * total_turnover
    stamp_duty = 0.00003 * buy_turnover
    gst = 0.18 * (brokerage + nse_fee + sebi_fee)
    total = brokerage + stt + nse_fee + sebi_fee + stamp_duty + gst

    return {
        "brokerage": round(brokerage, 2),
        "stt": round(stt, 2),
        "nse_fee": round(nse_fee, 2),
        "sebi_fee": round(sebi_fee, 2),
        "stamp_duty": round(stamp_duty, 2),
        "gst": round(gst, 2),
        "total": round(total, 2),
    }


def eval_strategy(
    strat_name: str,
    entry_prices: dict[str, float],
    curr_prices: dict[str, float],
    theo_entry_prices: dict[str, float],
    theo_curr_prices: dict[str, float],
    lots: int = BASE_LOTS,
) -> dict[str, Any]:
    leg_ids = STRATEGIES[strat_name]
    qty = lots * LOT_SIZE

    entry_credit_pts = sum(-LEG_BY_ID[lid]["qty_sign"] * entry_prices[lid] for lid in leg_ids)
    gross_mtm = sum((curr_prices[lid] - entry_prices[lid]) * LEG_BY_ID[lid]["qty_sign"] * qty for lid in leg_ids)
    charges = compute_charges(leg_ids, entry_prices, curr_prices, lots=lots)
    net_pnl = gross_mtm - charges["total"]

    theo_gross = sum((theo_curr_prices[lid] - theo_entry_prices[lid]) * LEG_BY_ID[lid]["qty_sign"] * qty for lid in leg_ids)
    theo_charges = compute_charges(leg_ids, theo_entry_prices, theo_curr_prices, lots=lots)
    theo_net_pnl = theo_gross - theo_charges["total"]

    return {
        "entry_credit_pts": round(entry_credit_pts, 2),
        "entry_credit_inr": round(entry_credit_pts * qty, 2),
        "gross_mtm": round(gross_mtm, 2),
        "charges": charges["total"],
        "charges_breakdown": charges,
        "net_pnl": round(net_pnl, 2),
        "theo_gross": round(theo_gross, 2),
        "theo_charges": theo_charges["total"],
        "theo_net_pnl": round(theo_net_pnl, 2),
        "live_vs_theo_diff": round(net_pnl - theo_net_pnl, 2),
    }


def _normalize_expiry(raw_expiry: Any) -> str:
    if raw_expiry is None:
        return ""
    if isinstance(raw_expiry, (int, float)):
        return datetime.fromtimestamp(raw_expiry / 1000.0, tz=IST).strftime("%Y-%m-%d")
    text = str(raw_expiry).strip()
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000.0, tz=IST).strftime("%Y-%m-%d")
    return text[:10]


def load_state() -> dict[str, Any]:
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def load_snapshots() -> list[dict[str, Any]]:
    if not SNAPSHOTS_FILE.exists():
        return []
    return json.loads(SNAPSHOTS_FILE.read_text(encoding="utf-8"))


def save_snapshots(snaps: list[dict[str, Any]]) -> None:
    SNAPSHOTS_FILE.write_text(json.dumps(snaps, indent=2) + "\n", encoding="utf-8")


def find_and_save_keys() -> dict[str, Any]:
    """Resolve NIFTY 05 JAN 27 keys for all 4 legs and store them in state.json."""
    print(f"Downloading NSE instrument master from {UPSTOX_NSE_INSTRUMENTS_URL} ...")
    resp = requests.get(UPSTOX_NSE_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    instruments = json.loads(gzip.decompress(resp.content).decode("utf-8"))

    needed = {(leg["strike"], leg["option_type"]): leg["id"] for leg in LEGS}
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
        if _normalize_expiry(inst.get("expiry")) != EXPIRY_DATE:
            continue
        pair = (int(round(float(inst["strike_price"]))), inst["instrument_type"])
        if pair in needed:
            lid = needed[pair]
            keys[lid] = inst["instrument_key"]
            contracts[lid] = {
                "instrument_key": inst["instrument_key"],
                "trading_symbol": inst.get("trading_symbol"),
                "lot_size": inst.get("lot_size"),
                "strike": pair[0],
                "option_type": pair[1],
            }

    missing = [leg["id"] for leg in LEGS if leg["id"] not in keys]
    if missing:
        raise RuntimeError(f"Missing keys for {EXPIRY_DATE}: {', '.join(missing)}")

    state = load_state()
    state["instrument_keys"] = keys
    state["contracts"] = contracts
    save_state(state)

    print(f"\nResolved {len(keys)} contracts for {EXPIRY_DATE} and updated {STATE_FILE.name}:")
    for leg in LEGS:
        info = contracts[leg["id"]]
        print(f"  {leg['id']:<14} -> {info['instrument_key']} | {info['trading_symbol']} | lot_size={info['lot_size']}")
    return keys


def fetch_ltps(access_token: str, instrument_keys: dict[str, str]) -> tuple[float, dict[str, float]]:
    token_to_lid = {instrument_keys[leg["id"]]: leg["id"] for leg in LEGS}
    all_keys = [SPOT_KEY, *token_to_lid.keys()]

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
        tok = entry.get("instrument_token")
        lp = entry.get("last_price")
        if tok is not None and lp is not None:
            by_token[tok] = float(lp)

    if SPOT_KEY not in by_token:
        raise KeyError(f"Missing spot LTP for {SPOT_KEY}")

    leg_ltps: dict[str, float] = {}
    for tok, lid in token_to_lid.items():
        if tok not in by_token:
            raise KeyError(f"Missing LTP for {lid} ({tok})")
        leg_ltps[lid] = by_token[tok]

    return by_token[SPOT_KEY], leg_ltps


def print_pending_preview(now_ist: datetime) -> None:
    t_yrs = PREVIEW_T_DAYS / 365.0
    preview_prices = {
        leg["id"]: round(black76_price(PREVIEW_SPOT, leg["strike"], t_yrs, PREVIEW_IV, leg["option_type"]), 2)
        for leg in LEGS
    }
    ic_credit = sum(-leg["qty_sign"] * preview_prices[leg["id"]] for leg in LEGS)
    charges = compute_charges(STRATEGIES["iron_condor"], preview_prices, preview_prices, lots=1)
    print(
        f"[{now_ist.isoformat(timespec='seconds')}] PENDING — before 2027-01-01 09:30 IST. "
        "No entry locked, no files written."
    )
    print(
        f"  Preview (Spot={PREVIEW_SPOT:.0f}, IV={PREVIEW_IV*100:.1f}%, T={PREVIEW_T_DAYS:.1f}d): "
        f"IC credit={ic_credit:.2f} pts (₹{ic_credit*LOT_SIZE:.2f}) | RT charges≈₹{charges['total']:.2f}"
    )
    for leg in LEGS:
        print(f"    {leg['id']:<14} | theo={preview_prices[leg['id']]:.2f}")


def run_snapshot(access_token: str | None, force: bool = False, dry_run: bool = False) -> None:
    now_ist = datetime.now(IST)
    ts_ist = now_ist.isoformat(timespec="seconds")
    state = load_state()

    if state.get("status") == "CLOSED" and not force:
        print(f"[{ts_ist}] CLOSED — final intraday exit already locked ({state.get('exit_timestamp_ist')}). No changes.")
        return

    if not state.get("instrument_keys") or len(state["instrument_keys"]) < len(LEGS):
        raise RuntimeError("Instrument keys missing in state.json. Run with --find-keys first.")

    if state.get("status") == "PENDING" and now_ist < ENTRY_DT and not force:
        print_pending_preview(now_ist)
        return

    if not access_token:
        raise RuntimeError("UPSTOX_ACCESS_TOKEN environment variable is required.")

    spot, curr_ltps = fetch_ltps(access_token, state["instrument_keys"])
    t_days, t_yrs = t_years_to_expiry(now_ist)

    just_entered = False
    if state.get("status") == "PENDING":
        just_entered = True
        entry_spot = round(spot, 2)
        entry_ts = ts_ist
        entry_ltps = {lid: round(val, 2) for lid, val in curr_ltps.items()}
        entry_dt_obj = now_ist
        state["status"] = "OPEN"
        state["entry_timestamp_ist"] = entry_ts
        state["entry_spot"] = entry_spot
        state["entry_prices"] = entry_ltps
    else:
        entry_spot = float(state["entry_spot"])
        entry_ts = str(state["entry_timestamp_ist"])
        entry_ltps = {k: float(v) for k, v in state["entry_prices"].items()}
        entry_dt_obj = datetime.fromisoformat(entry_ts)

    _, t_entry_yrs = t_years_to_expiry(entry_dt_obj)
    iv = float(state.get("base_iv", PREVIEW_IV))

    theo_entry_prices = {
        leg["id"]: black76_price(entry_spot, leg["strike"], t_entry_yrs, iv, leg["option_type"])
        for leg in LEGS
    }
    theo_curr_prices = {
        leg["id"]: black76_price(spot, leg["strike"], t_yrs, iv, leg["option_type"])
        for leg in LEGS
    }

    strat_results = {
        sname: eval_strategy(sname, entry_ltps, curr_ltps, theo_entry_prices, theo_curr_prices, lots=BASE_LOTS)
        for sname in STRATEGIES
    }

    # Lock and evaluate hypothetical entry-time cohorts (09:30, 10:00, 10:30 IST)
    entry_cohorts = state.setdefault("entry_cohorts", {label: None for label, _ in ENTRY_COHORTS})
    for label, cutoff_dt in ENTRY_COHORTS:
        if entry_cohorts.get(label) is None and now_ist >= cutoff_dt:
            if label == "09:30":
                entry_cohorts[label] = {
                    "entry_timestamp_ist": entry_ts,
                    "entry_spot": entry_spot,
                    "entry_prices": entry_ltps,
                }
            else:
                entry_cohorts[label] = {
                    "entry_timestamp_ist": ts_ist,
                    "entry_spot": round(spot, 2),
                    "entry_prices": {lid: round(val, 2) for lid, val in curr_ltps.items()},
                }

    cohort_results: dict[str, dict[str, Any]] = {}
    for label, _ in ENTRY_COHORTS:
        cinfo = entry_cohorts.get(label)
        if not cinfo:
            continue
        c_spot = float(cinfo["entry_spot"])
        c_dt = datetime.fromisoformat(str(cinfo["entry_timestamp_ist"]))
        c_prices = {k: float(v) for k, v in cinfo["entry_prices"].items()}
        _, t_c_yrs = t_years_to_expiry(c_dt)
        c_theo_entry = {
            leg["id"]: black76_price(c_spot, leg["strike"], t_c_yrs, iv, leg["option_type"])
            for leg in LEGS
        }
        cohort_results[label] = {
            sname: eval_strategy(sname, c_prices, curr_ltps, c_theo_entry, theo_curr_prices, lots=BASE_LOTS)
            for sname in STRATEGIES
        }

    snap: dict[str, Any] = {
        "timestamp_ist": ts_ist,
        "spot": round(spot, 2),
        "t_days": round(t_days, 6),
        "legs": {lid: round(curr_ltps[lid], 2) for lid in [l["id"] for l in LEGS]},
        "theo_legs": {lid: round(theo_curr_prices[lid], 2) for lid in [l["id"] for l in LEGS]},
        "strategies": strat_results,
        "cohorts": cohort_results,
    }

    tag = " [AUTO-ENTRY]" if just_entered else ""
    print(f"[{ts_ist}] Status={state['status']}{tag} | Spot={spot:.2f} | T={t_days:.4f}d | IV={iv*100:.1f}%")
    for sname, res in strat_results.items():
        print(
            f"  {sname:<12} | Gross={res['gross_mtm']:+8.2f} | Chg={res['charges']:6.2f} | "
            f"Net={res['net_pnl']:+8.2f} | TheoNet={res['theo_net_pnl']:+8.2f} | Diff={res['live_vs_theo_diff']:+7.2f}"
        )
    if cohort_results:
        summary = " | ".join(
            f"{lbl}: IC err={cohort_results[lbl]['iron_condor']['live_vs_theo_diff']:+.2f}"
            for lbl in cohort_results
        )
        print(f"  Cohorts -> {summary}")

    if dry_run:
        print("DRY RUN OK — no files modified.")
        return

    # Update Target / SL first-hit flags
    triggers = state.setdefault("triggers", {})
    for sname, res in strat_results.items():
        st_trig = triggers.setdefault(sname, {
            "target_hit": False,
            "target_hit_at": None,
            "sl_hit": False,
            "sl_hit_at": None,
        })
        if not st_trig["target_hit"] and res["net_pnl"] >= TARGET_NET_INR:
            st_trig["target_hit"] = True
            st_trig["target_hit_at"] = ts_ist
        if not st_trig["sl_hit"] and res["gross_mtm"] <= SL_GROSS_INR:
            st_trig["sl_hit"] = True
            st_trig["sl_hit_at"] = ts_ist

    snaps = load_snapshots()
    snaps.append(snap)
    save_snapshots(snaps)

    # Check intraday auto-close at/after 2027-01-01 15:15 IST
    if now_ist >= EXIT_DT:
        state["status"] = "CLOSED"
        state["exit_timestamp_ist"] = ts_ist
        state["exit_spot"] = round(spot, 2)
        state["exit_prices"] = {lid: round(curr_ltps[lid], 2) for lid in [l["id"] for l in LEGS]}
        print(f"[{ts_ist}] AUTO-CLOSED at/after 15:15 IST exit cutoff.")

    save_state(state)
    print(f"Saved {STATE_FILE.name} and appended snapshot #{len(snaps)} to {SNAPSHOTS_FILE.name}.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="2027-01-01 NIFTY 05 JAN 27 Iron Condor paper tracker.")
    parser.add_argument("--find-keys", action="store_true", help="Resolve 05 JAN 27 instrument keys into state.json.")
    parser.add_argument("--once", action="store_true", help="Run one lifecycle check/snapshot and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Preview/test without writing files.")
    parser.add_argument("--force", action="store_true", help="Bypass PENDING/CLOSED time guards.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.find_keys:
        find_and_save_keys()
        return

    token = os.environ.get("UPSTOX_ACCESS_TOKEN")
    run_snapshot(token, force=args.force, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
