# Skill: us-options-screen

## Purpose
Run the daily **US / SPY** options-selling screen. Evaluates every strike on the nearest
unexpired weekly expiry, applies the selling rules, scores each candidate, and delivers a ranked
recommendation (or a clear SKIP TODAY) to Telegram.

Data source: **Tastytrade API** (`tastytrade` SDK) via `scripts/us/tastytrade_client.py`.
Default underlying: **SPY** (most liquid; SPX is a drop-in alternative — change the symbol).

> **Key difference vs India:** Tastytrade provides **IVR natively** (market-metrics endpoint),
> so IV Rank is scored from **day one** — no 30-day bootstrap needed.

## When invoked
- By `scheduling/us/run.sh` via `claude -p` on weekday mornings (09:30 America/New_York).
- Interactively via the `/us-options-screen` Claude Code command for manual runs or testing.

## Inputs
- `checklist.md` — the hard rules (loaded at start of every run)
- `scoring-weights.yaml` — configurable thresholds and point weights
- Live data from `scripts/us/tastytrade_client.py` (option chain + Greeks + market metrics)
- Computed data from `scripts/us/` (indicators, max pain)

## Workflow

### Step 1 — Trading-day guard
Check today's date (weekday + NYSE holiday calendar).
- If market is **closed**: call `scripts/us/notify.py` with a one-line "Market closed — no run."
  message, persist nothing, exit cleanly.
- NYSE holidays: check declared market holidays and Saturdays/Sundays.

### Step 2 — Fetch data
Call `scripts/us/tastytrade_client.py` to retrieve (auth = Tastytrade session login):
1. **Nearest unexpired weekly expiry** — `get_option_chain("SPY")` exposes expirations.
2. **Full option chain** for that expiry. The client subscribes to the **dxfeed DXLink streamer**
   to collect per-strike `bid`, `ask`, `last`, `oi`, `volume`, and **Greeks**
   (`delta`, `gamma`, `theta`, `vega`, `rho`, `iv`), then unsubscribes. PCR computed here:
   `sum(put_oi) / sum(call_oi)`.
3. **Market metrics** — `get_market_metrics(["SPY"])` → **native `iv_rank`, `iv_percentile`**,
   plus underlying `last` (spot).

> **Phase 2 addition:** SPY OHLC history (daily) for RSI + MA.

### Step 3 — Compute
**Phase 1 (active):**
```
python scripts/us/max_pain.py   # → max_pain_strike (from per-strike OI — no extra call)
```
Delta, bid/ask, OI, spot, IV, **IVR (native)**, PCR (computed) all come from Step 2 — no IVR
script needed (unlike India). Max pain is the only compute in Phase 1.

> **Phase 2 addition:**
> ```
> python scripts/us/indicators.py  # → rsi_14, ma_200  (needs SPY 200-day candles)
> ```

### Step 4 — Apply hard filters (from checklist.md)
Discard any strike that fails ANY of these; do not score it:

**Phase 1 filters (active):**
- Delta outside 0.10–0.15 (absolute) → **REJECT** (core method — probability of hit; also encodes distance)
- Premium (mid of bid/ask) < $1.00 → **REJECT** (too thin after commissions; 100× multiplier)
- OI < 500 contracts → **REJECT** (illiquid strike — wide bid/ask; SPY strikes are usually deep)
- IVR < 30 → **REJECT outright** (very low IV — not worth selling premium at all)

> Distance: US uses **delta + expected move (1 SD)** rather than a fixed point gap. Delta
> 0.10–0.15 already sits ~1+ standard deviation OTM, so no fixed-points rule (unlike NIFTY's 350).

### Step 5 — Score remaining strikes
Call `scripts/us/scoring.py` for each surviving strike. Scoring uses `scoring-weights.yaml`.

**Phase 1 scoring (active — IVR native, so fully active day one):**

| Check | Max points | Data source |
|---|---|---|
| Delta in [0.10, 0.15] | 35 | Tastytrade Greeks (`delta`) |
| **IVR ≥ 50 (native)** | 30 | Tastytrade market metrics (`iv_rank`) — **active day one** |
| Strike beyond max pain + buffer | 20 | `max_pain.py` (chain OI) |
| PCR in [0.8, 1.2] | 15 | computed from chain OI |
| **Phase 1 total** | **100** | |

**Phase 2 scoring additions (deferred — requires `indicators.py` + SPY candle history):**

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
(e.g. "IVR too low (28) — premium not expensive enough to sell").

### Step 7 — Write narrative
For each recommended strike write 1–2 lines of plain-English reasoning citing the scored signals:
> "Delta 0.12 ✅ | IVR 58 (native) ✅ | beyond max pain ✅ | PCR 0.98 balanced ✅"

### Step 8 — Build and send report
```
python scripts/us/report_builder.py   # renders Telegram markdown (format in docs/architecture.md)
python scripts/us/notify.py            # HTTP POST to Telegram Bot API
```
If Telegram send fails: log the error, retry once, persist the report to SQLite regardless.

### Step 9 — Persist
Append to `data/us/history.db`:
- `iv_history`: today's date, symbol, ATM IV, IVR (native) — for trend/backtest
- `reports`: full structured report as JSON, `sent_ok` flag

### Step 10 — Log
`[YYYY-MM-DD] US run complete. Call: <strike>/<score>. Put: <strike>/<score>. Sent: yes/no.`
Or: `[YYYY-MM-DD] US SKIP TODAY — <reason>.`

---

## Output object (returned to caller)
```json
{
  "market": "us",
  "date": "YYYY-MM-DD",
  "expiry": "YYYY-MM-DD",
  "phase": "1",
  "overview": {
    "underlying": "SPY",
    "spot": 604.20,
    "atm_iv": 13.1,
    "ivr": 58,
    "ivr_source": "tastytrade_native",
    "pcr": 0.98,
    "max_pain": 600
  },
  "top_call": {"strike": 625, "premium": 1.15, "oi": 21000, "delta": 0.12, "score": 88, "sl": 2.30,
               "rationale": "Delta 0.12 ✅ | IVR 58 ✅ | beyond max pain ✅ | PCR 0.98 ✅"},
  "top_put":  {"strike": 585, "premium": 1.05, "oi": 18500, "delta": -0.13, "score": 85, "sl": 2.10,
               "rationale": "Delta 0.13 ✅ | IVR 58 ✅ | beyond max pain ✅ | PCR 0.98 ✅"},
  "risk_flags": [],
  "skip_today": false,
  "skip_reason": null
}
```

---

## Hard constraints (never violate)
- **Read-only:** never call any order placement, modification, or cancellation endpoint.
- **Secrets from `.env` only:** never print or log credentials (Tastytrade username/password).
- **SKIP is a valid, useful outcome** — do not force a recommendation when none qualifies.
