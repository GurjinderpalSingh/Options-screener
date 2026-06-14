# Skill: india-options-screen

## Purpose
Run the daily **India / NIFTY** options-selling screen. Evaluates every strike on the nearest
unexpired weekly expiry, applies the selling rules, scores each candidate, and delivers a ranked
recommendation (or a clear SKIP TODAY) to Telegram.

Data source: **Groww Trading API** (`growwapi` SDK) via `scripts/india/groww_client.py`.

## When invoked
- By `scheduling/india/run.sh` via `claude -p` on weekday mornings (04:00 UTC = 09:30 IST).
- Interactively via the `/india-options-screen` Claude Code command for manual runs or testing.

## Inputs
- `checklist.md` — the hard rules (loaded at start of every run)
- `scoring-weights.yaml` — configurable thresholds and point weights
- Live data from `scripts/india/groww_client.py` (option chain + candles)
- Computed data from `scripts/india/` (indicators, IVR, max pain)

## Workflow

### Step 1 — Trading-day guard
Check today's date (weekday + NSE holiday calendar).
- If market is **closed**: call `scripts/india/notify.py` with a one-line "Market closed — no run."
  message, persist nothing, exit cleanly.
- NSE holidays: check for declared market holidays and Saturdays/Sundays.

### Step 2 — Fetch data
Call `scripts/india/groww_client.py` to retrieve (auth = Groww TOTP flow → access token):
1. **Nearest unexpired weekly expiry** — filter `get_all_instruments()` CSV for NIFTY options
2. **Full option chain** for that expiry
   (`client.get_option_chain(exchange="NSE", underlying="NIFTY", expiry_date=...)`) →
   per-strike: `ltp`, `oi`, `volume`, `delta`, `gamma`, `theta`, `vega`, `rho`, `iv`,
   plus `underlying_ltp` (spot price). PCR computed here: `sum(put_oi) / sum(call_oi)`

> **Phase 2 addition:** NIFTY OHLC history — 200 trading days (`get_historical_candles()`) for RSI + MA

### Step 3 — Compute
**Phase 1 (active):**
```
python scripts/india/ivr.py        # → ivr_value, source="atm_iv_rank", confidence
                                   #   (returns None / not scored for first ~30 days — no history yet)
python scripts/india/max_pain.py   # → max_pain_strike (from per-strike OI — no extra API call)
```
Delta, LTP, OI, spot, PCR (computed), ATM IV are all available from the chain — no extra scripts.

> **Phase 2 addition:**
> ```
> python scripts/india/indicators.py  # → rsi_14, ma_200  (needs NIFTY 200-day candles)
> ```

### Step 4 — Apply hard filters (from checklist.md)
Discard any strike that fails ANY of these; do not score it:

**Phase 1 filters (active):**
- Distance from spot < 350 points → **REJECT** (sanity check; delta is the primary gate)
- Delta outside 0.10–0.15 (absolute) → **REJECT** (core method — probability of hit)
- LTP (premium) < ₹80 → **REJECT** (₹50 is too thin after brokerage + STT; NIFTY lot is 65)
- OI < 500 contracts → **REJECT** (illiquid strike — wide bid/ask; tune to 1000–2000 after observing data)

### Step 5 — Score remaining strikes
Call `scripts/india/scoring.py` for each surviving strike. Scoring uses `scoring-weights.yaml`.

**Phase 1 scoring (active):**

| Check | Max points | Data source |
|---|---|---|
| Delta in [0.10, 0.15] | 35 | Groww chain (`delta`) |
| IVR ≥ 50 (ATM-IV rank) | 30 | `ivr.py` — **inactive until ~30 days of history; until then unscored** |
| Strike beyond max pain + buffer | 20 | `max_pain.py` (chain OI) |
| PCR in [0.8, 1.2] | 15 | computed from chain OI |
| **Phase 1 total** | **100** | |

> Until IVR history accrues, ATM IV is shown in the report as an info signal but not scored;
> effective max during bootstrap is 70 pts. Adjust `min_total_score` awareness accordingly.

**Phase 2 scoring additions (deferred — requires `indicators.py` + NIFTY candle history):**

| Check | Points | Notes |
|---|---|---|
| RSI(14) in [40, 60] | +10 | Neutral/sideways market |
| MA(200) alignment | +10 | Strike aligned with trend bias |
| *Rebalance Phase 1 weights* | −20 | Reduce delta to 25, IVR to 20 |

Strikes scoring < 70 (`min_total_score`) are set aside.

### Step 6 — Make the recommendation
From scored strikes, pick:
- **Top CALL** — highest-scoring call strike **above spot**, beyond resistance, beyond max pain.
- **Top PUT** — highest-scoring put strike **below spot**, beyond support, beyond max pain.

If **no strike** reaches 70: output **SKIP TODAY** with the specific reason
(e.g. "IVR too low (32) — premium not expensive enough to sell").

IVR < 50 is a soft flag even if strikes pass: add ⚠️ to the report noting low-IV environment.

### Step 7 — Write narrative
For each recommended strike write 1–2 lines of plain-English reasoning citing the scored signals:
> "Delta 0.12 ✅ | IVR 61 (ATM-IV rank) ✅ | 450 pts beyond max pain ✅ | PCR 1.05 balanced ✅"

### Step 8 — Build and send report
```
python scripts/india/report_builder.py   # renders Telegram markdown (format in docs/architecture.md)
python scripts/india/notify.py            # HTTP POST to Telegram Bot API
```
If Telegram send fails: log the error, retry once, persist the report to SQLite regardless.

### Step 9 — Persist
Append to `data/india/history.db`:
- `iv_history`: today's date, symbol, ATM IV (from chain)
- `reports`: full structured report as JSON, `sent_ok` flag

### Step 10 — Log
`[YYYY-MM-DD] India run complete. Call: <strike>/<score>. Put: <strike>/<score>. Sent: yes/no.`
Or: `[YYYY-MM-DD] India SKIP TODAY — <reason>.`

---

## Output object (returned to caller)
```json
{
  "market": "india",
  "date": "YYYY-MM-DD",
  "expiry": "YYYY-MM-DD",
  "phase": "1",
  "overview": {
    "underlying": "NIFTY",
    "spot": 23907,
    "atm_iv": 12.4,
    "ivr": 42,
    "ivr_source": "atm_iv_rank",
    "pcr": 1.05,
    "max_pain": 23800
  },
  "top_call": {"strike": 24500, "ltp": 92, "oi": 8400, "delta": 0.12, "score": 75, "sl": 184,
               "rationale": "Delta 0.12 ✅ | IVR 42 ⚠️ | 700 pts beyond max pain ✅ | PCR 1.05 ✅"},
  "top_put":  {"strike": 23200, "ltp": 88, "oi": 6200, "delta": -0.13, "score": 80, "sl": 176,
               "rationale": "Delta 0.13 ✅ | IVR 42 ⚠️ | 600 pts beyond max pain ✅ | PCR 1.05 ✅"},
  "risk_flags": ["IVR 42 below 50 — low-IV environment, premium thinner than ideal"],
  "skip_today": false,
  "skip_reason": null
}
```

---

## Hard constraints (never violate)
- **Read-only:** never call any order placement, modification, or cancellation endpoint.
- **Secrets from `.env` only:** never print or log token values (Groww TOTP key/secret).
- **SKIP is a valid, useful outcome** — do not force a recommendation when none qualifies.
