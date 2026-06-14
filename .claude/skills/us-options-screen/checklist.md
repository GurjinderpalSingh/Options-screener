# US (SPY) Options-Selling Rules

Operational rules for the daily US screen. Hard constraints — a strike that fails any one of the
Pre-Trade Checks is **rejected** before scoring begins. Mirrors the India rules; differences are
the currency ($), the 100× contract multiplier, delta-based distance (no fixed point gap), and
**native IVR** from Tastytrade (active day one).

---

## Pre-Trade Checks (hard filters — all must pass)

| # | Check | Pass condition | Phase |
|---|---|---|---|
| 1 | Delta | Absolute delta is **0.10 – 0.15** (10–15% chance of hitting strike) — also the distance gate | Phase 1 |
| 2 | Minimum premium | Mid price ≥ **$1.00** (too thin after commissions; 100× multiplier = $100/contract) | Phase 1 |
| 3 | Liquidity (OI) | Open interest ≥ **500 contracts** — rejects illiquid strikes with wide bid/ask | Phase 1 |
| 4 | IVR floor | IVR ≥ **30** or **REJECT** outright — very low IV isn't worth selling | Phase 1 |
| 5 | IVR target | IVR ≥ 50 ideal (scored) — **native from Tastytrade, active day one** | Phase 1 |
| 6 | Stop loss headroom | Stop loss = **2× premium collected**; confirm it's manageable | Always |

> **Distance:** the US side uses **delta + expected move (1 SD)** rather than a fixed point gap.
> A 0.10–0.15 delta strike already sits ~1+ standard deviation OTM, so there is no "350 points"
> rule like NIFTY. (SPY's absolute price differs day to day; delta normalises distance.)

---

## Signals — what each means and the ideal value

| Signal | What it means | Ideal for selling | Phase |
|---|---|---|---|
| **Delta** | Probability (approx.) that the market reaches your strike | **0.10 – 0.15** — low chance, safe margin | ✅ Phase 1 |
| **IVR / IV Percentile** | Is current IV expensive vs the past year? | **Above 50** — IV elevated, premium rich | ✅ Phase 1 (**native, day one**) |
| **Max Pain** | Strike where most option buyers lose; price drifts here by expiry | Sell **beyond** max pain — pin-risk buffer | ✅ Phase 1 |
| **PCR (Put-Call Ratio)** | Market sentiment: > 1 bearish lean, < 1 bullish lean | **Near 1.0** — balanced = ideal for both sides | ✅ Phase 1 |
| **OI (Open Interest)** | Liquidity + where big players sit | OI ≥ 500; sell at/beyond high-OI walls | ✅ Phase 1 |
| **ATM IV** | Current at-the-money volatility | Higher = more premium — shown in report | ✅ Phase 1 (info) |
| **RSI (14)** | Momentum oscillator | **40 – 60** neutral = ideal for selling | 🔜 Phase 2 |
| **MA (200-day)** | Long-term trend direction | Spot above 200 MA = uptrend | 🔜 Phase 2 |
| **Support & Resistance** | Key price walls on the chart | Sell call above resistance, put below support | 🔜 Phase 2 |

---

## The 3 Core Methods

| Method | What it measures | Rule |
|---|---|---|
| **Std Deviation / Distance** | Expected price range for the expiry | Strike ~1+ SD OTM (encoded by delta 0.10–0.15) |
| **IVR** | Is IV historically high? | **Above 50** = premium expensive = good to sell |
| **Delta** | Probability of strike being hit | **Below 0.15** = sufficiently out-of-the-money |

---

## Strike Selection Logic

```
SELL CALL  →  strike > spot  AND  beyond resistance  AND  beyond max pain  AND  delta 0.10–0.15
SELL PUT   →  strike < spot  AND  beyond support     AND  beyond max pain  AND  delta 0.10–0.15
```

Pick the highest-scoring strike on each side. If no strike scores ≥ 70/100, output **SKIP TODAY**
with the reason (e.g. "IVR too low", "no strike at safe delta beyond max pain").

---

## Stop Loss Rule

Stop loss = **2× the premium collected**.
- Sell call at $1.15 → SL at $2.30
- Sell put at $1.05 → SL at $2.10

Always include the SL level in the report.

---

## SKIP TODAY conditions (document the reason clearly)

**Phase 1 (active):**
- No strike clears delta 0.10–0.15 AND premium ≥ $1.00 AND OI ≥ 500 simultaneously
- IVR < 30 — very low IV, premium too thin to justify the risk
- PCR extreme (< 0.6 or > 1.5) — market heavily one-sided, don't sell both sides
- Major event risk (FOMC, CPI, jobs report, earnings-driven vol) — skip or reduce size

**Phase 2 (once indicators are live):**
- Market in strong trend (RSI > 70 or < 30) — directional risk too high for naked selling
- Spot far from 200 MA with momentum — heightened directional-move risk

---

## Data source (automated)

All data is fetched via `scripts/us/tastytrade_client.py` wrapping the **Tastytrade API**
(`tastytrade` SDK; auth = session login). The client pulls the option chain + Greeks (via the
dxfeed DXLink streamer) and **native IV Rank** (market-metrics endpoint). PCR is computed from
chain OI. No manual lookup required.
