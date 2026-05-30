# Trading Screener — Build Plan

> Daily NIFTY options-selling screener. Runs locally on a schedule, pulls the live option chain
> **(strikes + OI + premium + Greeks + IV + spot + PCR) in one call from the Upstox API**,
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
| Data source | **Upstox Developer API** via the **official `upstox-python-sdk`** (single source) | Option Chain API returns market data **and** Greeks together — one call, no merge |
| Delivery | Telegram Bot API (HTTP) | Mobile-first, no email setup |

**Why Upstox (single source):** its Option Chain API returns, per strike, both the **market data**
(LTP, OI, volume, bid/ask) **and** the **Greeks** (delta/gamma/theta/vega/IV) plus the underlying
**spot price** and **PCR** — in a single response. This collapses the data layer to one provider
and one call (no second source, no strike-merge). Indices are first-class
(`NSE_INDEX|Nifty 50`, `NSE_INDEX|India VIX`). The earlier Kite-MCP and Angel-One-SmartAPI plans
are retired.

---

## 2. Data source — Upstox Developer API

All data is fetched through the **official `upstox-python-sdk`** (v2.27.0+, auto-generated from
Upstox's OpenAPI spec), wrapped in a small client in `scripts/` (no MCP). Auth is OAuth2 with a
daily access token; unattended runs use a scripted TOTP login (see §2.3). The SDK also offers a
`Configuration(sandbox=True)` mode used for the first dry run.

### 2.1 Option Chain API — the workhorse (one call)
SDK: `OptionsApi.get_put_call_option_chain(instrument_key="NSE_INDEX|Nifty 50", expiry_date=...)`
(REST equivalent `GET /option/chain`). Per strike, for **call and put**:
- **Market data:** `ltp`, `close_price`, `volume`, `oi` (open interest), `bid/ask price+qty`, `prev_oi`
- **Greeks:** `delta`, `gamma`, `theta`, `vega`, `iv` (implied volatility), `pop` (prob. of profit)
- **Strike-level extras:** underlying `spot price`, `pcr` (put-call ratio)

So OI, premium, delta, IV, spot, and PCR all arrive together — **no merge needed**.

### 2.2 Historical Candle Data (V3) — for indicators
SDK: `HistoryV3Api` (REST equivalent
`GET /v3/historical-candle/{instrument_key}/{unit}/{interval}/{to_date}/{from_date}`).
- NIFTY OHLC series (`NSE_INDEX|Nifty 50`) → RSI(14), MA(20/50/200), Bollinger.
- India VIX series (`NSE_INDEX|India VIX`) → IVR proxy (VIX percentile).
- India VIX current value → quote or latest candle.

### 2.3 Auth (the one operational wrinkle)
- OAuth2 Authorization-Code flow: redirect → `code` → exchange for `access_token`.
- **Token expires daily (~3:30 AM IST)** → generate a fresh one each morning before the run.
- **The SDK does not automate the headless login** — it only exchanges a `code` for a token and
  accepts a token you set on `Configuration`. So this step is ours regardless of SDK vs. raw.
- **Unattended login:** script the login to obtain the auth `code` without a browser, using
  Upstox **TOTP** (enable in the Upstox profile) + PIN (`requests` + `pyotp`), exchange for the
  token, then inject it into the SDK `Configuration.access_token`. Isolate this in
  `scripts/upstox_client.py` and cache the token for the day. (The unofficial `upstox-totp`
  package does this too, but we keep it as our own thin step, not a hard dependency.)

### 2.4 IVR
- **Now:** India VIX 52-week **percentile** (from Upstox VIX history) as the NIFTY IVR proxy.
- **Later:** accumulate daily **ATM IV** (from the Upstox chain) into SQLite for a true
  per-strike IVR once enough history exists; degrade gracefully until then.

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
│   ├── upstox_client.py           # OAuth/TOTP auth + option chain + historical candles + VIX
│   ├── indicators.py              # RSI, MA(20/50/200), Bollinger
│   ├── ivr.py                     # VIX-percentile proxy + ATM-IV-history IVR
│   ├── max_pain.py                # max pain from chain OI
│   ├── scoring.py                 # strike scoring against weights
│   ├── report_builder.py          # format Telegram markdown report
│   └── notify.py                  # Telegram Bot API send
├── data/
│   ├── history.db                 # SQLite — iv_history, reports
│   └── cache/                     # daily token + raw chain snapshots
├── scheduling/
│   ├── com.trading.screener.plist # launchd job (04:00 UTC weekdays)
│   └── run.sh                     # wrapper: Upstox token refresh + headless claude -p
├── logs/
├── tests/
│   ├── test_scoring.py
│   ├── test_indicators.py
│   ├── test_max_pain.py
│   ├── test_ivr.py
│   └── test_upstox_client.py      # parse logic against a captured chain sample
├── .env.example
├── .gitignore
├── CLAUDE.md
├── README.md
└── requirements.txt
```

No `.mcp.json` and no `pcr.py` — there is no MCP (Upstox is accessed via the official SDK), and
PCR comes straight from the Upstox chain response.

---

## 4. Components

### 4.1 Skill — `options-selling-rules`
The skill **orchestrates and judges**; deterministic math lives in `scripts/`.

`SKILL.md` workflow when invoked:
1. Load `checklist.md` (rules) and `scoring-weights.yaml` (thresholds).
2. Take the Upstox chain (strikes + OI/LTP + delta/IV + spot + PCR) + computed indicators.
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

### 4.2 Data client — `scripts/upstox_client.py`
Single network module; **wraps the official `upstox-python-sdk`** and exposes our own narrow
interface: (a) auth — scripted TOTP login → daily access token, cached in `data/cache/`, set on
the SDK `Configuration`; (b) `get_option_chain(expiry)` (via `OptionsApi.get_put_call_option_chain`)
→ normalized per-strike dict with OI, LTP, delta, IV, spot, PCR; (c) `get_candles(instrument_key,
...)` (via `HistoryV3Api`) for NIFTY + VIX history; (d) nearest **unexpired** expiry resolution
(via `OptionsApi.get_option_contracts`). The SDK choice stays behind this interface — nothing
downstream imports the SDK.

### 4.3 Scripts — compute (pure functions, no network)
- `indicators.py` — `calculate_rsi(prices, 14)`, `calculate_ma(prices, n)`,
  `calculate_bollinger(prices, 20, 2)`.
- `ivr.py` — `vix_percentile(vix_history)` (primary); `atm_iv_rank(iv_history)` once history
  exists; returns value + `source` + `confidence`.
- `max_pain.py` — `max_pain(chain)` from per-strike call/put OI.
- `scoring.py` — `score_strike(strike, market, weights) -> {score, reasons, recommended}`.
- `report_builder.py` — render Telegram markdown (format in architecture.md).
- `notify.py` — POST to `https://api.telegram.org/bot<token>/sendMessage`; secrets from `.env`.

(PCR is read directly from the Upstox chain — no separate script.)

### 4.4 Persistence — SQLite (`data/history.db`)
- `iv_history(date, symbol, atm_iv, india_vix)` — appended daily; powers IVR over time.
- `reports(date, symbol, payload_json, sent_ok)` — every report, for backtesting.

### 4.5 Scheduling — local launchd
- `scheduling/run.sh`: (1) refresh Upstox access token (TOTP login), (2) run headless
  `claude -p "<routine prompt>"` in the project dir, (3) log to `logs/`.
- `scheduling/com.trading.screener.plist`: launchd job at **04:00 UTC** (= 09:30 IST), Mon–Fri.
  Mac must be awake at run time.
- Routine prompt instructs Claude to: fetch chain + candles via `upstox_client.py` → run compute
  scripts → invoke the skill → build report → send via `notify.py` → persist. Includes
  weekday/holiday guard and "SKIP TODAY" path.

---

## 5. Implementation roadmap

### Phase 0 — Scaffold
- [ ] Create folder structure; `git init`; `.gitignore` (`.env`, `data/`, `logs/`, `__pycache__`).
- [ ] `.env.example`: Telegram (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`); Upstox
      (`UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI`, `UPSTOX_TOTP_SECRET`,
      `UPSTOX_PIN`, `UPSTOX_MOBILE`).
- [ ] `requirements.txt`: `upstox-python-sdk`, `pyotp`, `requests`, `pandas`, `numpy`, `pyyaml`,
      `python-dotenv`, `sqlalchemy`, `pytest`. (`pyotp`+`requests` drive the TOTP login step;
      the SDK handles all data calls.)
- [ ] `CLAUDE.md` (project context) + `README.md` (setup, incl. Upstox app creation + TOTP).

### Phase 1 — Connectivity
- [ ] Create an Upstox developer app → API key + secret + redirect URI; enable TOTP.
- [ ] `scripts/upstox_client.py`: wrap the SDK; implement scripted TOTP login → access token set
      on the SDK `Configuration` (cache for the day). Exercise first in `sandbox=True` mode.
- [ ] Fetch the NIFTY option chain (`get_put_call_option_chain`) for the nearest unexpired
      expiry; confirm per-strike `oi, ltp, delta, iv, spot, pcr` are present; print a sample.
- [ ] Fetch NIFTY + India VIX historical candles; confirm series for indicators + IVR proxy.
- [ ] Create Telegram bot (@BotFather) + chat id (@userinfobot); send a test via `notify.py`.

### Phase 2 — Compute layer + tests
- [ ] Implement `indicators.py`, `max_pain.py`, `ivr.py`, `scoring.py` with unit tests
      (and `upstox_client.py` parse test against a captured chain sample).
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
  `upstox_client.py` chain-parser against a captured sample.
- **Live shape check** (Phase 1) — exercise the client in SDK `sandbox=True` first, then confirm
  the Upstox chain response contains `oi, ltp, delta, iv, spot, pcr` per strike as assumed, and
  indices return candles.
- **End-to-end dry run** — `claude -p` once; confirm report correctness + Telegram delivery
  *before* enabling the schedule.
- **First-week monitoring** — eyeball scheduled reports vs. the checklist before acting on them.

---

## 7. Notes
- Secrets live only in `.env` (git-ignored): Telegram + Upstox creds. Never commit tokens.
- IVR is intentionally a VIX proxy at launch — documented behavior, not a bug.
- The system screens and reports; it does **not** place orders (no order endpoints used).
- Instrument keys: NIFTY = `NSE_INDEX|Nifty 50`; India VIX = `NSE_INDEX|India VIX`. Always
  resolve the nearest **unexpired** expiry for the chain.
