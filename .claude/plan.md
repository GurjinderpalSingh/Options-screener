# Trading Screener — Build Plan (India + US)

> A daily options-selling screener for **two markets**, India and US. Each weekday morning, for
> each market, it pulls the live option chain (strikes + OI + premium + Greeks + IV), applies the
> selling rules through a market-specific Skill, computes scoring in Python, and delivers a ranked
> recommendation (or "SKIP TODAY") to Telegram.

See [architecture.md](../docs/architecture.md) for the system design and data-flow detail.

---

## 1. Context — why this exists

A hands-off morning routine: before each market's open, get a ranked list of strikes worth
selling (and a clear "skip today" when nothing qualifies), delivered to the phone via Telegram.
The screening logic is **identical across markets**; only the data source and market-specific
parameters (symbol, currency, thresholds, IVR availability) differ.

The two markets are **fully isolated** — separate skills, scripts, schedules, and data stores —
so one can run, break, or evolve without touching the other.

| Aspect | India | US |
|---|---|---|
| Underlying | NIFTY (NSE index) | SPY (default; SPX swappable) |
| Data source | **Groww Trading API** (`growwapi`) | **Tastytrade API** (`tastytrade`) |
| Auth | TOTP flow → access token (per run) | session login (username/password) |
| Greeks / IV | from option chain | from dxfeed DXLink stream |
| **IVR** | computed (ATM-IV rank, active ~30 days in) | **native** (Tastytrade market metrics, day one) |
| PCR | computed from chain OI | computed from chain OI |
| Currency / multiplier | ₹ / lot 65 | $ / 100× |
| Schedule | 04:00 UTC = 09:30 IST | 09:30 America/New_York |
| Delivery | Telegram Bot API | Telegram Bot API |

The earlier Upstox / Kite-MCP / Angel-One plans are retired.

---

## 2. Shared methodology (same rules both markets)

The selling rules are market-agnostic (see each market's `checklist.md`):
- **Hard filters:** delta 0.10–0.15, premium floor, OI ≥ 500 (liquidity), IVR floor.
- **Scoring (100 pts):** delta (35) + IVR (30) + beyond-max-pain (20) + PCR near 1.0 (15).
- **Recommendation:** top CALL + top PUT, or SKIP TODAY if nothing clears `min_total_score` (70).
- **Stop loss:** 2× premium. **Read-only** w.r.t. the broker — never places orders.

India bootstraps IVR over ~30 days (own ATM-IV history); US has IVR natively from day one.

---

## 3. Data sources

### 3.1 India — Groww Trading API (`growwapi` SDK)
- **Auth (TOTP flow):** `pyotp.TOTP(GROWW_TOTP_SECRET).now()` → `GrowwAPI.get_access_token(GROWW_TOTP_KEY, totp=code)` → access token → `GrowwAPI(token)`. The access token is short-lived, so mint a fresh one each run. (Account must have **F&O segment enabled** + the API key granted market-data roles.)
- **Option chain (one call):** `client.get_option_chain("NSE", "NIFTY", expiry)` → per strike `ltp, oi, volume, delta, gamma, theta, vega, rho, iv` + `underlying_ltp` (spot). PCR computed from OI.
- **Expiry:** filter `get_all_instruments()` CSV (public, no auth) for NIFTY options → nearest future.
- **Candles (Phase 2):** `get_historical_candles("NSE","CASH","NSE-NIFTY",…,"1day")`.

### 3.2 US — Tastytrade API (`tastytrade` SDK)
- **Auth:** `Session(TASTYTRADE_USERNAME, TASTYTRADE_PASSWORD)` (free with a Tastytrade account).
- **Option chain + Greeks:** `get_option_chain("SPY")` for the chain; subscribe to the **dxfeed DXLink streamer** for per-strike `delta, gamma, theta, vega, rho, iv` + bid/ask/last/oi; unsubscribe. PCR computed from OI.
- **IVR (native):** `get_market_metrics(["SPY"])` → `iv_rank`, `iv_percentile` + spot.
- **Candles (Phase 2):** Tastytrade/dxfeed historical for RSI + MA.

---

## 4. Folder structure (dual-market, fully duplicated)

```
TradingScrenner/
├── .claude/
│   ├── plan.md                              # this file
│   ├── commands/
│   │   ├── india-options-screen.md          # /india-options-screen
│   │   └── us-options-screen.md             # /us-options-screen
│   └── skills/
│       ├── india-options-screen/{SKILL.md, checklist.md, scoring-weights.yaml}
│       └── us-options-screen/{SKILL.md, checklist.md, scoring-weights.yaml}
├── docs/
│   ├── architecture.md                      # dual-market system design
│   ├── india/options_checklist.md           # India rules reference
│   ├── us/options_checklist.md              # US rules reference
│   └── decisions/                           # ADRs
├── scripts/
│   ├── india/   groww_client.py  ivr.py  max_pain.py  scoring.py  report_builder.py  notify.py
│   │            indicators.py (Phase 2)  groww_options_demo.py (connectivity spike)
│   └── us/      tastytrade_client.py  max_pain.py  scoring.py  report_builder.py  notify.py
│                indicators.py (Phase 2)
├── data/
│   ├── india/   history.db  cache/          # NIFTY iv_history + reports; Groww instrument cache
│   └── us/      history.db  cache/          # SPY iv_history + reports
├── scheduling/
│   ├── india/   run.sh  com.trading.screener.india.plist   # 04:00 UTC weekdays
│   └── us/      run.sh  com.trading.screener.us.plist        # 09:30 ET weekdays
├── tests/
│   ├── india/   test_groww_client  test_scoring  test_max_pain  test_ivr
│   └── us/      test_tastytrade_client  test_scoring  test_max_pain
├── .env  .env.example  .gitignore  CLAUDE.md  README.md  requirements.txt
```

Fully duplicated per the chosen design: each market owns a complete copy of its compute scripts
(`scoring.py`, `max_pain.py`, `indicators.py`, `report_builder.py`, `notify.py`) so the two
markets stay fully isolated. No shared `common/` package.

---

## 5. Components

### 5.1 Skills (one per market — orchestrate + judge)
- `india-options-screen` and `us-options-screen`. Each: load `checklist.md` + `scoring-weights.yaml`,
  take the market's chain + computed signals, score strikes, pick top call/put or SKIP, write the
  narrative, return a structured object. 10-step workflow documented in each `SKILL.md`.

### 5.2 Data clients (I/O — the only network modules)
- `scripts/india/groww_client.py` — Groww TOTP auth + chain + candles + PCR compute + expiry.
- `scripts/us/tastytrade_client.py` — Tastytrade session + chain + Greeks stream + native IVR + PCR.
- Both expose the same shape (`get_option_chain()` → normalized per-strike dict, `get_candles()`).

### 5.3 Compute scripts (pure, per market)
- `max_pain.py` (from chain OI), `scoring.py` (against weights), `report_builder.py`, `notify.py`.
- India also has `ivr.py` (ATM-IV rank from history); US doesn't need it (native IVR).
- `indicators.py` (RSI/MA) — Phase 2 both markets.

### 5.4 Persistence — SQLite (per market)
- `data/india/history.db` and `data/us/history.db`: `iv_history` + `reports` tables each.

### 5.5 Scheduling — local launchd (per market)
- `scheduling/india/run.sh` (04:00 UTC) and `scheduling/us/run.sh` (09:30 ET): each runs
  `claude -p "<routine prompt>"` invoking the market's skill, logs to `logs/`.

---

## 6. Implementation roadmap (mirrored per market)

### Phase 0 — Scaffold ✅ (structure in place)
- [x] Dual-market folder structure; two skills; two commands.
- [ ] `.env.example`: Telegram + Groww (`GROWW_TOTP_KEY`, `GROWW_TOTP_SECRET`) + Tastytrade
      (`TASTYTRADE_USERNAME`, `TASTYTRADE_PASSWORD`).
- [ ] `requirements.txt`: `growwapi`, `pyotp`, `tastytrade`, `requests`, `pandas`, `numpy`,
      `pyyaml`, `python-dotenv`, `sqlalchemy`, `pytest`.

### Phase 1 — Connectivity (per market)
- **India:** Groww TOTP auth → option chain pull (proven via `groww_options_demo.py`; blocked only
  on F&O entitlement). Confirm per-strike `oi, ltp, delta, iv, spot`; compute PCR.
- **US:** Tastytrade session login → SPY chain + Greeks stream + native IVR. Confirm per-strike fields.
- Telegram bot test via each `notify.py`.

### Phase 2 — Compute + tests (per market)
- `max_pain.py`, `scoring.py` (+ India `ivr.py`) with unit tests; client parse tests against
  captured samples. `report_builder.py` snapshot tests.

### Phase 3 — Skill + persistence (per market)
- Wire SQLite (`iv_history`, `reports`); dry-run each skill on a captured chain snapshot.

### Phase 4 — End-to-end + schedule (per market)
- Manual `claude -p` run → confirm report in Telegram → add `run.sh` + launchd plist.

### Phase 5 — Refinement
- Backtest vs outcomes; tune weights; India IVR flips to true ATM-IV rank once history accrues;
  add indicators (RSI/MA); optional BANKNIFTY / additional US underlyings.

---

## 7. Verification
- **Unit tests** (`pytest tests/india tests/us`) for pure scripts + client parsers.
- **Live shape check** (Phase 1) — confirm each provider returns the assumed per-strike fields.
- **End-to-end dry run** — `claude -p` once per market; confirm report + Telegram before scheduling.

---

## 8. Notes
- Secrets only in `.env` (git-ignored): Telegram, Groww TOTP key/secret, Tastytrade creds.
- India IVR scoring is inactive for ~30 runs by design (bootstraps ATM-IV history); US IVR is native.
- **Read-only** — no order endpoints, either market.
- India needs **F&O segment + market-data roles** on the Groww account/key (current blocker).
