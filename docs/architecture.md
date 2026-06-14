# Trading Screener — Architecture (India + US)

System design for the daily options-selling screener across **two markets**, India (NIFTY via
Groww) and US (SPY via Tastytrade). For build steps see [.claude/plan.md](../.claude/plan.md);
for the rules see [india](india/options_checklist.md) / [us](us/options_checklist.md) checklists.

---

## 1. Design principles

1. **Two markets, one methodology.** India and US run the **same screening logic** (delta + IVR +
   max pain + PCR scoring). Only the data adapter and market parameters differ. The two markets are
   **fully isolated** — separate skills, scripts, schedules, and SQLite stores.
2. **One source per market, fetch ready-made.** India: Groww `get_option_chain()` (Greeks + IV +
   OI in one call). US: Tastytrade (chain + Greeks via dxfeed + **native IV Rank**). We compute only
   what the API doesn't give: PCR (from OI), max pain, India's IVR, indicators (Phase 2).
3. **Network in one module per market.** `scripts/india/groww_client.py` and
   `scripts/us/tastytrade_client.py` are the only code that touches the network. Each wraps its
   official SDK and exposes the same shape; nothing downstream imports the SDK. All math is pure.
4. **Skill = orchestration + judgment.** One skill per market sequences the run, applies the rules,
   writes the narrative, and makes the skip/no-skip call.
5. **Local-first.** Everything runs on the Mac (broker APIs block datacenter IPs).
6. **Graceful degradation.** Missing/low-confidence data degrades to a documented fallback
   (e.g. India IVR unscored until history accrues) rather than failing silently.

---

## 2. System diagram

```
                 macOS launchd  (per market, weekdays)
        india: 04:00 UTC = 09:30 IST          us: 09:30 America/New_York
                  │                                      │
                  ▼                                      ▼
        scheduling/india/run.sh                 scheduling/us/run.sh
                  │                                      │
                  ▼                                      ▼
        Headless Claude (claude -p)             Headless Claude (claude -p)
        Skill: india-options-screen             Skill: us-options-screen
                  │                                      │
        ┌─────────┴─────────┐                  ┌─────────┴─────────┐
        ▼ (I/O)             ▼ (compute)         ▼ (I/O)            ▼ (compute)
 scripts/india/        scripts/india/      scripts/us/        scripts/us/
 groww_client.py       ivr, max_pain,      tastytrade_client  max_pain,
 (growwapi, TOTP)      scoring, report     (tastytrade,       scoring, report
 chain+Greeks+IV       builder, notify     session) chain+    builder, notify
        │                   │              Greeks+native IVR        │
        └───────┬───────────┘                   └──────┬───────────┘
                ▼                                       ▼
      SQLite data/india/history.db          SQLite data/us/history.db
                └───────────────┬───────────────────────┘
                                ▼
                        Telegram Bot API → 📱
```

---

## 3. Data-flow sequence (one daily run, either market)

1. **launchd** fires the market's `run.sh` → headless Claude with the routine prompt.
2. **Trading-day guard** — weekend / market holiday → send nothing (or "market closed"), exit.
3. **Resolve expiry** — nearest unexpired weekly expiry for the underlying.
4. **Fetch chain (one logical call):** normalized per strike — OI, premium, **delta, IV**, spot.
   PCR computed from OI. (US also pulls **native IVR**; India computes ATM-IV rank if history exists.)
5. **Compute:** max pain (from OI); India IVR; (Phase 2: RSI/MA from candles).
6. **Score:** each strike vs `scoring-weights.yaml`; pick top call + top put, or **SKIP TODAY**.
7. **Persist:** append ATM IV (+ IVR) to `iv_history`; store the report in `reports`.
8. **Report:** `report_builder.py` renders markdown; `notify.py` sends to Telegram.
9. **Log** to `logs/`.

---

## 4. Component responsibilities

| Component | Type | Responsibility |
|---|---|---|
| `scheduling/{india,us}/` (launchd + run.sh) | Infra | Trigger daily per market, run Claude, log |
| Skill `india-options-screen` / `us-options-screen` | Orchestration | Sequence run, apply rules, narrative, skip call |
| `scripts/india/groww_client.py` (wraps `growwapi`) | I/O | Groww TOTP auth + chain + candles + PCR |
| `scripts/us/tastytrade_client.py` (wraps `tastytrade`) | I/O | Session auth + chain + Greeks + native IVR + PCR |
| `scripts/{india,us}/*` (compute) | Compute | max pain, IVR (India), scoring, report, notify |
| SQLite `data/{india,us}/history.db` | Storage | iv_history, reports (per market) |

Fully duplicated per market — no shared package — so the markets evolve independently.

---

## 5. Data-source matrix

| Signal | India (Groww) | US (Tastytrade) |
|---|---|---|
| Chain: strikes, OI, premium, volume | `get_option_chain()` | chain + dxfeed stream |
| **Delta / IV (+ greeks)** | same call | dxfeed DXLink stream |
| Underlying spot | `underlying_ltp` | market metrics / quote |
| **IVR** | computed (ATM-IV rank, ~30d in) | **native** (`iv_rank`) day one |
| **PCR** | computed `sum(put_oi)/sum(call_oi)` | computed `sum(put_oi)/sum(call_oi)` |
| Max pain | `max_pain.py` (chain OI) | `max_pain.py` (chain OI) |
| Daily OHLC (Phase 2) | `get_historical_candles()` | Tastytrade/dxfeed history |
| Score / recommendation | `scoring.py` + skill | `scoring.py` + skill |

---

## 6. IVR strategy (differs by market)

- **US — native (day one).** Tastytrade's market-metrics endpoint returns `iv_rank` /
  `iv_percentile` directly. Scored immediately.
- **India — bootstrapped.** No Groww IVR endpoint. Each run appends ATM IV to `iv_history`; once
  ~30 days accrue, `ivr.py` ranks today's ATM IV against that history. Until then IVR is shown as
  info only (unscored). ATM IV is recorded from day one.

---

## 7. Execution & scheduling
- **Local launchd**, per market. India: 04:00 UTC (= 09:30 IST), Mon–Fri. US: 09:30
  America/New_York, Mon–Fri (the plist uses local ET; DST handled by the OS).
- **Auth at run time:**
  - India — Groww **TOTP exchange**: `pyotp` code + `GROWW_TOTP_KEY` → `get_access_token()` →
    fresh access token (short-lived, minted each run). Requires F&O segment + data roles on the key.
  - US — Tastytrade **session login** (username/password) → session token for the run.

---

## 8. Failure modes & graceful degradation

| Failure | Behavior |
|---|---|
| Weekend / market holiday | No-op (or one-line "market closed"); no false report |
| Auth fails (Groww TOTP / Tastytrade session) | Retry (3×, backoff); else alert to Telegram + log, skip run |
| Chain/candle fetch fails | Retry; on persistent failure, alert + log |
| India IVR history insufficient | IVR shown as info, unscored (documented) |
| No strike clears threshold | Send **SKIP TODAY** with reason (valid outcome) |
| Telegram send fails | Log + retry; report still persisted to SQLite |
| Groww 403 (no F&O / data roles) | Alert + log; enable F&O segment + key roles on Groww to fix |

---

## 9. Persistence schema (SQLite, per market)

```sql
CREATE TABLE iv_history (
  date    TEXT,        -- YYYY-MM-DD
  symbol  TEXT,        -- NIFTY | SPY
  atm_iv  REAL,        -- ATM implied volatility
  ivr     REAL,        -- IV rank (US native; India once history exists)
  PRIMARY KEY (date, symbol)
);

CREATE TABLE reports (
  date         TEXT,
  symbol       TEXT,
  payload_json TEXT,   -- full structured report
  sent_ok      INTEGER,
  PRIMARY KEY (date, symbol)
);
```

---

## 10. Security
- All secrets in `.env` (git-ignored): Telegram bot token + chat id; Groww `GROWW_TOTP_KEY` /
  `GROWW_TOTP_SECRET`; Tastytrade `TASTYTRADE_USERNAME` / `TASTYTRADE_PASSWORD`. `.env.example`
  holds placeholders only.
- `data/` and `logs/` are git-ignored (account-linked).
- **Read-only with respect to both brokers** — screens and reports only; no order endpoints called.

---

## 11. Telegram report format (per market)

```
🎯 <MARKET> OPTIONS REPORT          (NIFTY / SPY)
📅 <date> | Expiry: <next weekly>

📊 MARKET
Price: <spot>          Trend: vs 200 MA (Phase 2)
IVR: <ivr> (<source>)  PCR: <pcr>   Max Pain: <strike>

💰 RECOMMENDATIONS
🔴 SELL CALL <K> | Premium <p> | Delta 0.12 | Score 85/100 | SL <2p>
   → beyond max pain, low delta, IVR ok
🟢 SELL PUT  <K> | Premium <p> | Delta -0.13 | Score 80/100 | SL <2p>

⚠️ RISK CHECK: <flags>
```

Currency symbol and IVR source line vary by market (₹ / ATM-IV rank vs $ / native).

---

## 12. Extensibility
- **More underlyings** — BANKNIFTY (India) or additional US symbols: same pipeline, change the symbol.
- **Swap a data source** — only that market's client changes; scoring untouched.
- **Third market** — add `scripts/<market>/`, a `<market>-options-screen` skill, a command, and a
  schedule, mirroring the existing two.
