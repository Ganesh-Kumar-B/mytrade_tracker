# MyTrade Tracker — Research Notes & Expiry-Day IV Log

Persistent log of market observations, model-validation findings, and open research questions to revisit across **multiple expiries**.

> **Important:** Right now we only have **1 completed expiry (`2026-12-29`)**. Treat observations below as **baseline #1** — do not draw broad statistical conclusions until we collect **8–12+ weekly expiries**.

---

## Open Research Questions

1. **Expiry-Day IV Curve (across expiry dates only):**
   - Does the 0-DTE ATM IV jump overnight from `D-1 close` → `D0 09:20` consistently (due to calendar-clock vs. **6.25 trading-hour** time)?
   - How quickly does 0-DTE IV bleed from `09:20 → 14:30 IST`, and does using **trading-time `T`** fix 0-DTE Black-76 calendar pricing?
   - When do intraday IV spikes occur (e.g., selloffs, European open ~`12:30–13:30 IST`)?
2. **Forward Basis Decay (`F − Spot`):**
   - Log live **Nifty Futures LTP** (or ATM put-call parity `C − P + K`) directly inside trackers so Black-76 never relies on a hardcoded `r` or `F = Spot`.
3. **NSE Closing VWAP vs. Last Spot Tick (`15:00–15:30 IST`):**
   - Measure the gap between Upstox's `15:30` spot tick and the actual option-implied VWAP settlement on every expiry day.
4. **Calendar IV Sensitivity:**
   - Track how much intraday IV shifts move `05 JAN / 12 JAN`-style calendars (and whether a `±₹200–₹400` cushion holds across volatile weeks).
5. **Pre-Expiry Exit Rule (`Mon 15:15` vs `Tue 14:30` vs `Tue 15:30`):**
   - Compare net P&L, drawdown, and Black-76 accuracy when exiting on **D-1 `15:15 IST`** vs. expiry afternoon **`14:30 IST`** vs. holding to settlement.

---

## Logged Expiry Baselines

### Expiry #1 — `NIFTY 29 DEC 26` (`Mon Dec 28 → Tue Dec 29, 2026`)
- **Spot range:** `25,154.25` (Tue `15:00`) → `25,418.70` (Tue `09:50`).
- **Closing `15:30:41` Spot tick vs. VWAP settlement:**
  - Upstox spot tick: **`25,223.45`**
  - Option-implied NSE `15:00–15:30` VWAP settlement: **`~25,177.85`** (`25250 PE = 72.30` → `25,177.70`; `25300 PE = 122.00` → `25,178.00`) — **`45.6 pt` gap**.

#### Observed `25200` Put-Call Parity Basis & Annualized IV (Calendar `T`)
| IST Time | Spot | Parity `F` | Basis (`F−S`) | `T` (hrs) | `25200 CE / PE` | Implied IV |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `28 Dec 09:30` | `25,186.20` | `25,237.60` | `+51.40` | `29.99h` | `111.10 / 73.50` | `15.47%` |
| `28 Dec 10:30` | `25,310.00` | `25,363.40` | `+53.40` | `28.99h` | `194.45 / 31.05` | `15.54%` |
| `28 Dec 12:30` | `25,278.15` | `25,306.10` | `+27.95` | `26.99h` | `144.40 / 38.30` | `14.39%` |
| `28 Dec 14:30` | `25,310.95` | `25,345.40` | `+34.45` | `24.99h` | `170.85 / 25.45` | `14.37%` |
| `28 Dec 15:30` | `25,352.00` | `25,364.85` | `+12.85` | `23.99h` | `186.85 / 22.00` | `14.84%` |
| `29 Dec 09:20` | `25,329.05` | `25,329.05` | `+0.00` | `6.16h` | `145.15 / 16.10` | **`22.34%`** *(overnight jump)* |
| `29 Dec 10:20` | `25,344.25` | `25,349.25` | `+5.00` | `5.16h` | `156.25 / 7.00` | `20.30%` |
| `29 Dec 11:20` | `25,304.95` | `25,309.90` | `+4.95` | `4.16h` | `117.90 / 8.00` | `19.08%` |
| `29 Dec 12:20` | `25,223.55` | `25,226.85` | `+3.30` | `3.16h` | `49.95 / 23.10` | `18.27%` |
| `29 Dec 13:20` | `25,186.00` | `25,189.55` | `+3.55` | `2.16h` | `27.95 / 38.40` | `20.86%` *(midday bump)* |
| `29 Dec 14:20` | `25,175.00` | `25,176.85` | `+1.85` | `1.16h` | `11.45 / 34.60` | `18.20%` |
| `29 Dec 15:00` | `25,154.25` | `25,159.85` | `+5.60` | `0.49h` | `1.85 / 42.00` | `17.68%` |
| `29 Dec 15:20` | `25,185.35` | `25,175.20` | `−10.15` | `0.16h` | `0.20 / 25.00` | `12.87%` *(VWAP crush)* |

#### Blind Black-76 Findings (`2026-12-28 → 2026-12-29`)
- **Same-expiry trades (pre-`15:30`):**
  - `citadel_25400` (`74` rows): **`₹154` MAE**, `0.994` corr (on `₹7,342` swing!). Blew up only inside **`15:00–15:30`** (`₹989` avg, `₹2,949` max at `15:30`).
  - `bull_put_spread_25100` (`05 JAN`, `37` rows, `r=6.5%`): **`₹31` MAE**, `0.980` corr. *(Naive `r=0%` raw MAE was `₹260` solely due to missing futures carry.)*
  - `bear_call_spread_25600` (`05 JAN`, `37` rows, `r=6.5%`): **`₹59` MAE**, `0.989` corr.
- **Calendar spreads:**
  - `JAN05 / JAN12` (non-0-DTE, `37` rows): **`₹195` MAE**, `0.962` corr — dipped `~₹300–₹400` midday (worst `₹480` @ `12:50`), zero `15:30` blow-up (`15:20` error `−₹42`).
  - `DEC29 / JAN05` (0-DTE front leg): **Broken** (`₹462` MAE, `0.432` corr, `15:20` error `−₹1,588`, `15:30` error `−₹2,413`). Front legs sat at `~22.5%` IV vs `~12%` back legs.

#### Working Hypothesis to Test Next (Starting `05 JAN 27` Expiry)
- **Exit rule:** Test exiting/rolling on **`D-1` (`Mon 15:15 IST`)** or **`D0` before `14:30 IST`** — avoids both the `15:00–15:30` VWAP settlement gap and late gamma spikes.
- **Model upgrade idea:** Test **trading-hours `T`** (counting only `09:15–15:30` NSE minutes) alongside **live Nifty Futures `F`** on the next weekly expiry.

---

### Upcoming Expiry Slots (Append After Close)
- **Expiry #2 — `NIFTY 05 JAN 27`:** *Pending (`Tue Jan 5, 2027, 15:35 IST`)*
- **Expiry #3 — `NIFTY 12 JAN 27`:** *Pending*

---

## Historical India VIX Study (`2016-12-30 → 2026-12-29`, `2,449` Trading Days)
Source: Yahoo Finance `^INDIAVIX` (30-day forward implied volatility).

- **Latest close (`2026-12-29`):** **`13.10`** *(calm/low regime — near P30, below 10y median `14.74`)*
- **10-Year Percentiles:** `P05 = 11.00`, `P25 = 12.70`, `Median = 14.74`, `P75 = 18.28`, `P90 = 22.49`, `P95 = 25.24`
- **Extremes:** Min `9.15` (`2025-12-26`), Max `83.61` (`2020-03-24`); mean-reverts back into `12–18` after spikes (`2019` `28.7`, `2020` `83.6`, `2022` `32.0`, `2024` `26.8`, `2026` `27.9`).
- **Weekday Pattern — Expiry-Day Crush Proof:**
  - **10-Year Avg (mostly Thu expiry):** `Mon +3.15%`, `Tue −0.71%`, `Wed −0.35%`, **`Thu −1.07%` (biggest crush)**, `Fri −0.33%`.
  - **Post-Sep 2025 (`n = 326`, after Nifty shifted to *Tuesday* expiry):** `Mon +2.74%` *(avg Close `14.43` — highest!)*, **`Tue −1.89%` *(avg Close `13.60` — biggest crush & lowest!)* **, `Wed −0.61%`, `Thu −0.16%`, `Fri +0.85%`.
- **Takeaway for Strategy Selection:** When India VIX sits near `12–13` (like right now), **calendars/double calendars** historically have less IV-crush downside and more IV-spike upside than when VIX sits above `20`; conversely, credit spreads collect thinner premiums and carry spike risk. *(Historical tendencies only — not predictive guarantees.)*

### VIX-Regime Strategy Playbook *(Logged `2026-12-31`, Educational Reference)*
- **Low VIX (`~12–14`, e.g. `13.10` right now):**
  1. **#1 Non-directional:** **Double Calendar** (`05 JAN / 12 JAN` or `30 vs 60 DTE`) — cheap long-vega hedge, less crush risk, benefits if VIX lifts back toward `15–16`; test exiting **`Mon 15:15 IST`** before Tuesday expiry crush & 0-DTE noise.
  2. **#2 Directional:** **Debit Spread** (Bull Call / Bear Put, `30–45 DTE`) — cheaper long leg, capped loss.
  3. **Selective:** **Balanced Iron Condor** (wider wings) — better R:R (`~1.1:1` on `25100/25600`) than 1-sided credit spreads.
  4. **Weakest fit:** **1-sided Far-OTM Credit Spread** — thin credit vs large max loss (e.g. `100spread` `7.2:1`); wait for VIX spikes.
- **High VIX (`18–22+`):** Re-evaluate premium-selling setups (**Iron Condors / Credit Spreads**) once elevated IV actually pays for the tail risk.
- **Budget guardrail (`~₹25k` learning phase):** Paper-trade Nifty multi-leg spreads (`~₹33k–₹65k` exposure margin) through `05 JAN 27` & `12 JAN 27` at **₹0 risk** while tracking `Mon 15:15` vs `Tue expiry`.
