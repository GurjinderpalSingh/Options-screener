# Trading Screener — Architecture

System design for the daily NIFTY options-selling screener. For the build steps and roadmap
see [.claude/plan.md](../.claude/plan.md); for the trading rules see
[options_checklist.md](options_checklist.md).

---

## 1. Design principles

1. **One source, one call.** The **Groww** `get_option_chain()` returns market data **and**
   Greeks together per strike (plus spot), so the data layer is a single provider with no
   strike-merge. PCR is computed from chain OI (1 line — data already in memory).
   Sensibull/Opstra (no API), Kite (no Greeks), Angel One SmartAPI (Greeks split from data),
   and Upstox (daily OAuth/TOTP complexity) were evaluated and dropped.
2. **Fetch ready-made; compute only the rest.** Groww gives OI, premium, delta, IV, spot.
   We compute only what the API doesn't provide: PCR (from chain OI), max pain, IVR, scoring.
3. **Network in one module; everything else pure.** `scripts/groww_client.py` — which **wraps
   the official `growwapi` SDK** — is the only thing that touches the network. The SDK stays
   behind this module; nothing downstream imports it. All math is pure and unit-tested in
   `scripts/`.
4. **Skill = orchestration + judgment.** The Skill sequences the run, applies the rules, writes
   the narrative/risk flags, and makes the skip/no-skip call.
5. **Local-first.** Everything runs on the Mac (broker APIs block datacenter IPs; local scripts
   aren't reachable from the cloud).
6. **Graceful degradation.** Missing or low-confidence data (IVR history not yet sufficient,
   a Groww API outage) degrades to a documented fallback rather than failing silently.

---

## 2. System diagram

```
                    macOS launchd  (04:00 UTC weekdays = 09:30 IST)
                              │
                              ▼
                    scheduling/run.sh
                    (claude -p → log  — no token refresh, Groww key is permanent)
                              │
                              ▼
              ┌──────────────────────────────────┐
              │   Headless Claude (claude -p)     │
              │   Skill: options-selling-rules    │  orchestrates the run
              └──────────────────────────────────┘
                  │                          │
       ┌──────────┘                          └──────────────┐
       ▼  (I/O — fetch)                                      ▼  (compute)
┌──────────────────────────────────┐              ┌──────────────────────┐
│  scripts/groww_client.py         │              │  scripts/ (pure)     │
│  growwapi SDK (official)         │              │  ivr, max_pain,      │
│  • Option Chain: OI, LTP, delta, │              │  scoring,            │
│    IV, spot  (ONE call)          │   ── data ──▶│  report_builder      │
│  • Historical candles (NIFTY)    │              └──────────────────────┘
│  • API key auth (permanent)      │                       │
└──────────────────────────────────┘                       │
                  └─────────────────────┬─────────────────-┘
                                        ▼
                            ┌──────────────────────────┐
                            │  SQLite  data/history.db  │
                            │  iv_history, reports      │
                            └──────────────────────────┘
                                        │
                                        ▼
                            ┌──────────────────────────┐
                            │  scripts/notify.py        │
                            │  Telegram Bot API (HTTP)  │
                            └──────────────────────────┘
                                        ▼
                                  📱 Telegram
```

---

## 3. Data-flow sequence (one daily run)

1. **launchd** fires `run.sh`: start headless Claude with the routine prompt (no token refresh
   needed — Groww API key is permanent, loaded from `.env`).
2. **Trading-day guard** — weekend/NSE holiday → send nothing (or "market closed") and exit.
3. **Resolve expiry** — nearest **unexpired** weekly expiry for NIFTY.
4. **Fetch chain (one call):** `groww_client.get_option_chain(expiry)` → per strike: OI, LTP,
   volume, **delta, IV**, plus underlying **spot**. PCR computed here from chain OI.
5. **Fetch candles:** NIFTY OHLC history (200 days, for Phase 2 indicators).
6. **Compute (scripts):** RSI(14), MA(20/50/200), Bollinger; max pain (from chain OI); IVR
   (VIX percentile now, ATM-IV rank once history exists). PCR is taken from the chain directly.
7. **Score (skill → scoring.py):** each strike scored against `scoring-weights.yaml`; pick top
   call + top put, or **SKIP TODAY** with a reason.
8. **Persist:** append today's ATM IV + VIX to `iv_history`; store the report in `reports`.
9. **Report:** `report_builder.py` renders markdown; `notify.py` sends to Telegram.
10. **Log:** stdout/stderr to `logs/`.

---

## 4. Component responsibilities

| Component | Type | Responsibility | Does NOT do |
|---|---|---|---|
| `scheduling/` (launchd + run.sh) | Infra | Trigger daily, run Claude, log (no token refresh) | Trading logic |
| Skill `options-selling-rules` | Orchestration | Sequence run, apply rules, narrative, skip call | Heavy math (delegates to scripts) |
| `scripts/groww_client.py` (wraps official `growwapi` SDK) | I/O | API key auth + option chain (OI/LTP/delta/IV/spot) + PCR compute + candles | Indicators, scoring |
| `scripts/*` (compute) | Compute | Indicators, max pain, IVR, scoring, report, notify | Network fetch (except the client) |
| SQLite | Storage | IV history, report history | Logic |

**Separation rationale:** keeping math out of the data client makes the logic testable offline
(no network/auth) and lets the source change with a single-file edit.

---

## 5. Data-source matrix (all Groww)

All fetches go through the **official `growwapi` SDK**, wrapped by `scripts/groww_client.py`.

| Signal | Source | Fetched or computed |
|---|---|---|
| Option chain: strikes, OI, LTP, volume | Groww `get_option_chain()` | Fetched |
| **Delta / IV (+ gamma/theta/vega/rho)** | Groww `get_option_chain()` | **Fetched (same call)** |
| Underlying spot price | Groww `get_option_chain()` (`underlying_ltp`) | Fetched |
| **PCR** | Chain OI | **Computed: `sum(put_oi)/sum(call_oi)` — 1 line** |
| Daily OHLC (history) | Groww `get_historical_candle_data()` (daily) | Fetched |
| IVR | `scripts/ivr.py` | Computed — ATM-IV rank from `iv_history` (active after 30+ days) |
| Max pain | `scripts/max_pain.py` (from chain OI) | Computed |
| RSI / MA | `scripts/indicators.py` | Computed — Phase 2 |
| Strike score / recommendation | `scripts/scoring.py` + skill | Computed |

---

## 6. IVR strategy

No India API exposes IV Rank directly, so it is built from our own accumulated data:

- **Day 1–30 (bootstrapping).** No IVR scoring yet. Each run appends the chain's **ATM IV**
  (from `get_option_chain()`) to `iv_history`. ATM IV is shown in the report as an info signal
  so the reader has context, but it is not scored.
- **After 30+ days (true IVR).** `ivr.py` computes ATM IV rank: where does today's ATM IV sit
  relative to our own 30–365 day history? Returns `ivr_value`, `source="atm_iv_rank"`, and
  `confidence` (based on history length). IVR scoring activates automatically.

This is better than a VIX proxy — it is the real per-strike IV rank for NIFTY, derived from
actual chain data. No external VIX dependency required. Improves continuously as history accrues.

---

## 7. Execution & scheduling

- **Local launchd**, not cloud (broker IP blocking + local scripts unreachable remotely).
- **Time:** 04:00 UTC = 09:30 IST, Mon–Fri. The Mac must be awake (power-schedule / `caffeinate`).
- **Trigger:** `run.sh` runs `claude -p "<routine prompt>"` in the project directory — no
  token-refresh step needed.

### Authentication — zero operational overhead
Groww uses a **permanent API key** (no expiry, no daily refresh). Setup is one-time only:
subscribe to the Groww Trading API → copy the key into `.env` as `GROWW_API_KEY`. At runtime:
```python
from growwapi import GrowwAPI
client = GrowwAPI(os.getenv("GROWW_API_KEY"))
```
No OAuth flow, no TOTP, no token caching, no `pyotp` dependency. `run.sh` is a straight
`claude -p` call — the single biggest operational simplification over Upstox.

---

## 8. Failure modes & graceful degradation

| Failure | Behavior |
|---|---|
| Weekend / NSE holiday | No-op (or one-line "market closed"); no false report |
| Groww API key invalid / expired | Alert to Telegram + log, skip run (key is permanent — failure means key was revoked or subscription lapsed) |
| Groww chain/candle fetch fails | Retry (3×, backoff); on persistent failure, alert + log |
| Insufficient IV history | IVR falls back to VIX-percentile proxy with confidence flag |
| No strike clears threshold | Send **SKIP TODAY** with reason (valid, useful outcome) |
| Telegram send fails | Log + retry; report still persisted to SQLite |

---

## 9. Persistence schema (SQLite)

```sql
CREATE TABLE iv_history (
  date       TEXT,        -- YYYY-MM-DD
  symbol     TEXT,        -- e.g. NIFTY
  atm_iv     REAL,        -- ATM implied volatility (from Groww chain)
  PRIMARY KEY (date, symbol)
);

CREATE TABLE reports (
  date         TEXT,
  symbol       TEXT,
  payload_json TEXT,      -- full structured report (recommendations, scores, market)
  sent_ok      INTEGER,   -- 1 if delivered to Telegram
  PRIMARY KEY (date, symbol)
);
```

`iv_history` accumulates ATM IV from the Groww chain — powers IVR once 30+ days exist.
`reports` powers later backtesting against actual outcomes.

---

## 10. Security

- All secrets live in `.env` (git-ignored): Telegram bot token + chat id; `GROWW_API_KEY`.
  `.env.example` holds placeholders only. Groww instrument CSV cache lives in `data/cache/`
  (also git-ignored).
- `data/` and `logs/` are git-ignored (account-linked data).
- The system is **read-only with respect to the broker** — it screens and reports, it does not
  place orders (no order endpoints are called).

---

## 11. Telegram report format

```
🎯 NIFTY OPTIONS REPORT
📅 28 May 2026 | Expiry: <next weekly>

📊 MARKET
Price: 23,907 (▲)
Trend: vs 200 MA ✅
VIX: 14.98 (Normal)
IVR: 42 — LOW  (source: VIX proxy)
PCR: 1.0x (Balanced)
Max Pain: <strike>

💰 RECOMMENDATIONS
🔴 SELL CALL <K>  | Premium ₹<p> | Delta 0.12 | Score 85/100 | SL ₹<2p>
   → beyond max pain, low delta, IVR ok
🟢 SELL PUT  <K>  | Premium ₹<p> | Delta -0.13 | Score 80/100 | SL ₹<2p>
   → strong support, RSI neutral, fat premium

⚠️ RISK CHECK: <flags>
📈 Breakeven range: <low> — <high>
```

The `IVR` line shows its `source` so the reader knows the confidence.

---

## 12. Extensibility

- **Add BANKNIFTY / stocks** — same pipeline, change the `underlying` parameter.
- **Swap the data source** — `scripts/groww_client.py` is the only contract; replacing Groww
  with another provider is a single-file change, no impact on scoring.
- **Probability-of-profit (POP)** — check if Groww returns it per strike; can be added to scoring later.
- **Future US market** — a Tastytrade backend (Greeks + IVR native) could slot in behind the
  same scripts/skill scoring layer.
