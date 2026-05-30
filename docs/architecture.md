# Trading Screener — Architecture

System design for the daily NIFTY options-selling screener. For the build steps and roadmap
see [.claude/plan.md](../.claude/plan.md); for the trading rules see
[options_checklist.md](options_checklist.md).

---

## 1. Design principles

1. **One source, one call.** The **Upstox** Option Chain API returns market data **and** Greeks
   together per strike (plus spot + PCR), so the data layer is a single provider with no
   strike-merge. Sensibull/Opstra are excluded (no public API); Kite (no Greeks) and Angel One
   SmartAPI (Greeks split from OI/LTP, index quirks) were evaluated and dropped.
2. **Fetch ready-made; compute only the rest.** Upstox gives OI, premium, delta, IV, spot, PCR.
   We compute only what no API provides: indicators (RSI/MA/Bollinger), max pain, IVR, scoring.
3. **Network in one module; everything else pure.** `scripts/upstox_client.py` — which **wraps
   the official `upstox-python-sdk`** — is the only thing that touches the network. The SDK
   choice stays behind this module; nothing downstream imports it. All math is pure and
   unit-tested in `scripts/`.
4. **Skill = orchestration + judgment.** The Skill sequences the run, applies the rules, writes
   the narrative/risk flags, and makes the skip/no-skip call.
5. **Local-first.** Everything runs on the Mac (broker APIs block datacenter IPs; local scripts
   aren't reachable from the cloud).
6. **Graceful degradation.** Missing or low-confidence data (IVR history, an Upstox outage)
   degrades to a documented fallback rather than failing silently.

---

## 2. System diagram

```
                    macOS launchd  (04:00 UTC weekdays = 09:30 IST)
                              │
                              ▼
                    scheduling/run.sh
                    (Upstox TOTP login → fresh access token → claude -p → log)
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
│  scripts/upstox_client.py        │              │  scripts/ (pure)     │
│  upstox-python-sdk (official)    │              │  indicators, ivr,    │
│  • Option Chain: OI, LTP, delta, │              │  max_pain, scoring,  │
│    IV, spot, PCR  (ONE call)     │   ── data ──▶│  report_builder      │
│  • Historical candles (NIFTY,VIX)│              └──────────────────────┘
│  • OAuth/TOTP → SDK token        │                       │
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

1. **launchd** fires `run.sh`: scripted Upstox TOTP login → fresh daily access token (cached),
   then start headless Claude with the routine prompt.
2. **Trading-day guard** — weekend/NSE holiday → send nothing (or "market closed") and exit.
3. **Resolve expiry** — nearest **unexpired** weekly expiry for NIFTY.
4. **Fetch chain (one call):** `upstox_client.get_option_chain(expiry)` → per strike: OI, LTP,
   volume, bid/ask, **delta, IV**, plus underlying **spot** and **PCR**.
5. **Fetch candles:** NIFTY OHLC history (indicators) + India VIX history (IVR proxy).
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
| `scheduling/` (launchd + run.sh) | Infra | Trigger daily, refresh Upstox token, run Claude, log | Trading logic |
| Skill `options-selling-rules` | Orchestration | Sequence run, apply rules, narrative, skip call | Heavy math (delegates to scripts) |
| `scripts/upstox_client.py` (wraps official `upstox-python-sdk`) | I/O | Auth + option chain (OI/LTP/delta/IV/spot/PCR) + candles | Indicators, scoring |
| `scripts/*` (compute) | Compute | Indicators, max pain, IVR, scoring, report, notify | Network fetch (except the client) |
| SQLite | Storage | IV history, report history | Logic |

**Separation rationale:** keeping math out of the data client makes the logic testable offline
(no network/auth) and lets the source change with a single-file edit.

---

## 5. Data-source matrix (all Upstox)

All fetches go through the **official `upstox-python-sdk`** (`OptionsApi`, `HistoryV3Api`),
wrapped by `scripts/upstox_client.py`.

| Signal | Source | Fetched or computed |
|---|---|---|
| Option chain: strikes, OI, LTP, volume, bid/ask | Upstox Option Chain API | Fetched |
| **Delta / IV (+ gamma/theta/vega, POP)** | Upstox Option Chain API | **Fetched (same call)** |
| Underlying spot price | Upstox Option Chain API | Fetched |
| **PCR** | Upstox Option Chain API | **Fetched (no compute)** |
| Daily OHLC (history) | Upstox Historical Candle V3 | Fetched |
| India VIX (current + history) | Upstox (`NSE_INDEX\|India VIX`) | Fetched |
| RSI / MA / Bollinger | `scripts/indicators.py` | Computed |
| IVR | `scripts/ivr.py` | Computed — VIX percentile now; ATM-IV rank later |
| Max pain | `scripts/max_pain.py` (from chain OI) | Computed |
| Strike score / recommendation | `scripts/scoring.py` + skill | Computed |

---

## 6. IVR strategy

No India API exposes IV Rank, so it is derived locally in two stages:

- **Stage 1 — VIX percentile proxy (day one).** India VIX is a 30-day IV measure for NIFTY; its
  percentile over the trailing ~52 weeks is a sound proxy for NIFTY IVR and is immediately
  available from Upstox VIX history. `ivr.py` returns the value plus `source="vix_proxy"` and a
  confidence flag.
- **Stage 2 — true per-strike IVR (over time).** Each run appends the chain's **ATM IV** to
  `iv_history`. Once ~52 weeks of snapshots accrue, `ivr.py` ranks current ATM IV against that
  real history. Until then it falls back to Stage 1.

Intentional, documented behavior — useful from day one, improving as history accrues.

---

## 7. Execution & scheduling

- **Local launchd**, not cloud (broker IP blocking + local scripts unreachable remotely).
- **Time:** 04:00 UTC = 09:30 IST, Mon–Fri. The Mac must be awake (power-schedule / `caffeinate`).
- **Trigger:** `run.sh` refreshes the Upstox token, then runs `claude -p "<routine prompt>"` in
  the project directory so the scripts are in scope.

### Daily authentication (the one operational wrinkle)
Upstox uses OAuth2 with an access token that **expires daily (~3:30 AM IST)**. The official SDK
does **not** automate this login — it only exchanges an auth `code` for a token and accepts a
token you set on `Configuration`. So for an unattended run, `scripts/upstox_client.py` performs a
**scripted TOTP login** (Upstox API key/secret + mobile + PIN + TOTP from the secret, via
`requests` + `pyotp`) to obtain the auth `code`, exchanges it for a fresh access token, sets that
token on the SDK `Configuration`, and caches it for the day. This is the only fiddly setup step;
once working it is fully hands-off (no browser, no manual login).

---

## 8. Failure modes & graceful degradation

| Failure | Behavior |
|---|---|
| Weekend / NSE holiday | No-op (or one-line "market closed"); no false report |
| Upstox auth fails | Retry login (3×, backoff); else alert to Telegram + log, skip run |
| Upstox chain/candle fetch fails | Retry; on persistent failure, alert + log |
| Insufficient IV history | IVR falls back to VIX-percentile proxy with confidence flag |
| No strike clears threshold | Send **SKIP TODAY** with reason (valid, useful outcome) |
| Telegram send fails | Log + retry; report still persisted to SQLite |

---

## 9. Persistence schema (SQLite)

```sql
CREATE TABLE iv_history (
  date       TEXT,        -- YYYY-MM-DD
  symbol     TEXT,        -- e.g. NIFTY
  atm_iv     REAL,        -- ATM implied volatility (from Upstox chain)
  india_vix  REAL,        -- India VIX close (from Upstox)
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

`iv_history` powers the IVR upgrade; `reports` powers later backtesting against actual outcomes.

---

## 10. Security

- All secrets live in `.env` (git-ignored): Telegram bot token + chat id; Upstox
  `api_key`/`api_secret`/`redirect_uri`/`totp_secret`/`pin`/`mobile`. `.env.example` holds
  placeholders only. The cached daily token lives in `data/cache/` (also git-ignored).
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

- **Add BANKNIFTY / stocks** — same pipeline, change the instrument key.
- **Swap the data source** — `scripts/upstox_client.py` is the only contract; replacing Upstox
  with another provider is a single-file change, no impact on scoring.
- **Probability-of-profit (POP)** — Upstox returns it per strike; can be added to scoring later.
- **Future US market** — a Tastytrade backend (Greeks + IVR native) could slot in behind the
  same scripts/skill scoring layer.
