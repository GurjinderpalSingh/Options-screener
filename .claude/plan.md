# Trading Screener — Build Plan

> Daily NIFTY options-selling screener. Runs locally on a schedule, pulls the live option chain
> **(strikes + OI + premium + Greeks + IV + spot) in one call from the Groww API**,
> applies the user's selling rules through a Skill, computes indicators/scoring in Python
> scripts, and delivers a report to Telegram.

See [architecture.md](../docs/architecture.md) for the system design and data-flow detail.

---

## 1. Context — why this exists

The goal is a hands-off morning routine: every trading day before the open, get a ranked list
of NIFTY strikes worth selling (and a clear "skip today" when nothing qualifies), delivered to
the phone via Telegram. The trading logic already lives in [options_checklist.md](../docs/options_checklist.md);
this project turns that checklist into an automated, repeatable screen.

| Decision | Choice | Why |
|---|---|---|
| Market | India / NIFTY (NSE) | User's market |
| Execution | Local Mac (scheduled) | Broker APIs block datacenter IPs; local scripts only run locally |
| Data source | **Groww Trading API** via the **official `growwapi` SDK** (single source) | `get_option_chain()` returns market data **and** Greeks together — one call, no merge |
| Delivery | Telegram Bot API (HTTP) | Mobile-first, no email setup |

**Why Groww (single source):** `get_option_chain(exchange, underlying, expiry_date)` returns,
per strike, both **market data** (LTP, OI, volume) **and** **Greeks** (delta/gamma/theta/vega/IV)
plus the underlying **spot price** — in one call. PCR is computed from the chain OI (1 line, data
already in memory). Auth is a **permanent API key** — no daily OAuth/TOTP dance. The earlier
Upstox, Kite-MCP, and Angel-One-SmartAPI plans are retired.

---

## 2. Data source — Groww Trading API

All data is fetched through the **official `growwapi` SDK** (v1.5.0+), wrapped in
`scripts/groww_client.py` (no MCP). Auth is a **permanent API key** read once from `.env` —
no daily token refresh, no TOTP, no OAuth complexity.

### 2.1 Option Chain — the workhorse (one call)
```python
client.get_option_chain(exchange="NSE", underlying="NIFTY", expiry_date="YYYY-MM-DD")
```
Per strike, for **call and put**:
- **Market data:** `ltp`, `oi` (open interest), `volume`
- **Greeks:** `delta`, `gamma`, `theta`, `vega`, `rho`, `iv` (implied volatility)
- **Spot:** `underlying_ltp` — current NIFTY spot price
- **PCR:** ⚠️ not in response → **computed: `sum(put_oi) / sum(call_oi)` across all strikes (1 line)**

### 2.2 Historical Candle Data — for indicators (Phase 2)
```python
client.get_historical_candle_data(
    trading_symbol, exchange, segment,
    start_time, end_time, interval_in_minutes=1440   # daily
)
```
- NIFTY OHLC (daily, up to 3 years) → RSI(14), MA(200) when Phase 2 activates.
- Returns: timestamp, open, high, low, close, volume per candle.

### 2.3 Expiry resolution
No built-in expiry lookup. Resolution: call `get_all_instruments()` → download instrument CSV
→ filter rows where `underlying=NIFTY`, `instrument_type=options` → find nearest future expiry date.
This CSV is cached; refresh weekly or on first run.

### 2.4 Auth — zero complexity
```python
from growwapi import GrowwAPI
client = GrowwAPI(os.getenv("GROWW_API_KEY"))
```
API key is permanent — loaded from `.env` at startup, no refresh logic, no token caching.
`run.sh` no longer needs a token-refresh step.

### 2.5 IVR
- **Now:** Each run seeds `iv_history` with today's ATM IV (from the chain). Once 30+ days
  accumulate, `ivr.py` computes a true ATM IV rank against our own history.
- **Day 1–30:** IVR not scored — ATM IV shown in the report as an info signal only.
  No VIX dependency. The IVR scoring activates automatically once history is sufficient.

---

## 3. Folder structure

```
TradingScrenner/
├── .claude/
│   ├── plan.md                    # this file
│   ├── commands/
│   │   └── options-screen.md      # /options-screen slash command for Claude Code
│   └── skills/options-selling-rules/
│       ├── SKILL.md               # orchestration instructions for Claude
│       ├── checklist.md           # selling rules (sourced from options_checklist.md)
│       └── scoring-weights.yaml   # configurable thresholds
├── docs/
│   ├── architecture.md            # system design
│   ├── options_checklist.md       # original trading rules reference
│   └── decisions/                 # architecture decision records (ADRs)
├── scripts/
│   ├── groww_client.py            # Groww API key auth + option chain + historical candles
│   ├── indicators.py              # RSI, MA(200) — Phase 2
│   ├── ivr.py                     # ATM-IV rank from iv_history — activates after 30+ days
│   ├── max_pain.py                # max pain from chain OI
│   ├── scoring.py                 # strike scoring against weights
│   ├── report_builder.py          # format Telegram markdown report
│   └── notify.py                  # Telegram Bot API send
├── data/
│   ├── history.db                 # SQLite — iv_history, reports
│   └── cache/                     # instrument CSV cache + chain snapshots
├── scheduling/
│   ├── com.trading.screener.plist # launchd job (04:00 UTC weekdays)
│   └── run.sh                     # wrapper: headless claude -p (no token refresh needed)
├── logs/
├── tests/
│   ├── test_scoring.py
│   ├── test_indicators.py
│   ├── test_max_pain.py
│   ├── test_ivr.py
│   └── test_groww_client.py       # parse logic against a captured chain sample
├── .env.example
├── .gitignore
├── CLAUDE.md
├── README.md
└── requirements.txt
```

No `.mcp.json` and no `pcr.py` — there is no MCP (Groww is accessed via the official SDK), and
PCR is computed from chain OI (`sum(put_oi) / sum(call_oi)`) — data already in memory.

---

## 4. Components

### 4.1 Skill — `options-selling-rules`
The skill **orchestrates and judges**; deterministic math lives in `scripts/`.

`SKILL.md` workflow when invoked:
1. Load `checklist.md` (rules) and `scoring-weights.yaml` (thresholds).
2. Take the Groww chain (strikes + OI/LTP + delta/IV + spot) + computed PCR + indicators.
3. Score every strike (delegating math to `scripts/scoring.py`).
4. Decide top call / top put, or **SKIP TODAY** with reason if nothing clears the threshold.
5. Write the human-readable reasoning + risk flags.
6. Return a structured object (top_call_strike, top_put_strike, market_overview,
   risk_warnings, skip_today).

`scoring-weights.yaml` (initial, tunable):
```yaml
delta_range: [0.10, 0.15]
delta_score: 30
ivr_threshold: 50
ivr_score: 20
max_pain_buffer: 100        # points beyond max pain
max_pain_score: 15
rsi_range: [40, 60]
rsi_score: 10
ma_alignment_score: 10      # strike aligned with 200-MA trend
min_premium: 50             # ₹
premium_score: 15
min_total_score: 70
min_distance_points: 350    # strike distance from spot (checklist rule)
```

`checklist.md` = copy of [options_checklist.md](../options_checklist.md), kept in sync.

### 4.2 Data client — `scripts/groww_client.py`
Single network module; **wraps the official `growwapi` SDK** and exposes our own narrow
interface: (a) auth — `GrowwAPI(os.getenv("GROWW_API_KEY"))` at startup, permanent key, no
refresh; (b) `get_option_chain(expiry)` (via `client.get_option_chain()`) → normalized per-strike
dict with OI, LTP, delta, IV, spot; PCR computed here from OI; (c) `get_candles(symbol, ...)`
(via `client.get_historical_candle_data()`) for NIFTY OHLC; (d) `get_nearest_expiry()` — filters
`get_all_instruments()` CSV for NIFTY options, returns nearest future date (CSV cached in
`data/cache/`). The SDK stays behind this interface — nothing downstream imports it.

### 4.3 Scripts — compute (pure functions, no network)
- `indicators.py` — `calculate_rsi(prices, 14)`, `calculate_ma(prices, n)`,
  `calculate_bollinger(prices, 20, 2)`.
- `ivr.py` — `atm_iv_rank(iv_history)` once 30+ days of history exist; returns value + `source`
  + `confidence`. Day 1–30: returns `None` (shown as info-only in report, not scored).
- `max_pain.py` — `max_pain(chain)` from per-strike call/put OI.
- `scoring.py` — `score_strike(strike, market, weights) -> {score, reasons, recommended}`.
- `report_builder.py` — render Telegram markdown (format in docs/architecture.md §11).
- `notify.py` — POST to `https://api.telegram.org/bot<token>/sendMessage`; secrets from `.env`.

PCR is computed in `groww_client.py` (`sum(put_oi) / sum(call_oi)`) — no separate script.

### 4.4 Persistence — SQLite (`data/history.db`)
- `iv_history(date, symbol, atm_iv, india_vix)` — appended daily; powers IVR over time.
- `reports(date, symbol, payload_json, sent_ok)` — every report, for backtesting.

### 4.5 Scheduling — local launchd
- `scheduling/run.sh`: (1) run headless `claude -p "<routine prompt>"` in the project dir
  (no token refresh step — Groww API key is permanent), (2) log to `logs/`.
- `scheduling/com.trading.screener.plist`: launchd job at **04:00 UTC** (= 09:30 IST), Mon–Fri.
  Mac must be awake at run time.
- Routine prompt instructs Claude to: fetch chain via `groww_client.py` → run compute scripts →
  invoke the skill → build report → send via `notify.py` → persist. Includes weekday/holiday
  guard and "SKIP TODAY" path.

---

## 5. Implementation roadmap

### Phase 0 — Scaffold
- [ ] Create folder structure; `git init`; `.gitignore` (`.env`, `data/`, `logs/`, `__pycache__`).
- [ ] `.env.example`: Telegram (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`); Groww (`GROWW_API_KEY`).
- [ ] `requirements.txt`: `growwapi`, `requests`, `pandas`, `numpy`, `pyyaml`, `python-dotenv`,
      `sqlalchemy`, `pytest`.
- [ ] `CLAUDE.md` (project context) + `README.md` (setup: subscribe to Groww API, paste key).

### Phase 1 — Connectivity
- [ ] Subscribe to Groww Trading API → copy API key into `.env` as `GROWW_API_KEY`.
- [ ] `scripts/groww_client.py`: init `GrowwAPI(key)`; implement `get_nearest_expiry()` (filter
      instruments CSV); implement `get_option_chain(expiry)` → print a sample chain and confirm
      per-strike `oi, ltp, delta, iv, spot` are present; compute and log PCR.
- [ ] Fetch NIFTY historical OHLC candles (daily, 200 days); confirm series shape.
- [ ] Create Telegram bot (@BotFather) + chat id (@userinfobot); send a test via `notify.py`.

### Phase 2 — Compute layer + tests
- [ ] Implement `max_pain.py`, `ivr.py`, `scoring.py` with unit tests
      (and `groww_client.py` parse test against a captured chain JSON sample).
- [ ] Implement `report_builder.py`; snapshot-test the rendered report.

### Phase 3 — Skill + persistence
- [ ] Author `options-selling-rules` skill (SKILL.md, checklist.md, scoring-weights.yaml).
- [ ] Wire SQLite (`iv_history`, `reports`); append ATM IV (from the chain) each run.
- [ ] Dry-run the skill on a captured chain snapshot.

### Phase 4 — End-to-end + schedule
- [ ] Manual full run: `claude -p` once → confirm a correct report lands in Telegram.
- [ ] Add `run.sh` + launchd plist; load the job.
- [ ] Monitor the first ~5 trading-day runs for accuracy before trusting it.

### Phase 5 — Refinement
- [ ] Backtest recommendations vs. actual expiry outcomes (uses `reports`).
- [ ] Tune `scoring-weights.yaml`.
- [ ] Once enough IV history accrues, switch IVR from VIX-proxy to true per-strike rank.
- [ ] Optional: BANKNIFTY (same pipeline, different instrument key).

---

## 6. Verification

- **Unit tests** (`pytest tests/`) for pure scripts (scoring, indicators, max pain, IVR) and the
  `groww_client.py` chain-parser against a captured chain JSON sample.
- **Live shape check** (Phase 1) — confirm the Groww chain response contains
  `oi, ltp, delta, iv, underlying_ltp` per strike as documented; confirm NIFTY candles return.
- **End-to-end dry run** — `claude -p` once; confirm report correctness + Telegram delivery
  *before* enabling the schedule.
- **First-week monitoring** — eyeball scheduled reports vs. the checklist before acting on them.

---

## 7. Notes
- Secrets live only in `.env` (git-ignored): Telegram + Groww API key. Never commit tokens.
- IVR scoring is inactive for the first 30 runs — by design, not a bug. ATM IV is shown in the
  report as an info signal and seeds `iv_history` from day one.
- The system screens and reports; it does **not** place orders (no order endpoints used).
- Instrument identification: use `get_all_instruments()` CSV; NIFTY options filter:
  `underlying=NIFTY`, `exchange=NSE`. Always resolve the nearest **unexpired** expiry.
