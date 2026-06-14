# NIFTY Options-Selling Rules

Operational rules for the daily screen. These are hard constraints — a strike that fails any
one of the Pre-Trade Checks is **rejected** before scoring begins.

---

## Pre-Trade Checks (hard filters — all must pass)

| # | Check | Pass condition | Phase |
|---|---|---|---|
| 1 | Distance from spot | Strike is **≥ 350 points** away from current NIFTY spot | Phase 1 |
| 2 | Delta | Absolute delta is **0.10 – 0.15** (10–15% chance of hitting strike) | Phase 1 |
| 3 | Minimum premium | LTP ≥ **₹80** (₹50 is too thin after brokerage + STT; NIFTY lot is 65) | Phase 1 |
| 4 | Liquidity (OI) | Open interest ≥ **500 contracts** — rejects illiquid strikes with wide bid/ask spreads | Phase 1 |
| 5 | IVR environment | IVR ≥ 50 — scored in Phase 1, hard gate consideration in Phase 2 | Phase 1 (soft) |
| 6 | Stop loss headroom | Stop loss = **2× premium collected**; confirm it's manageable | Always |

---

## Signals — what each means and the ideal value

| Signal | What it means | Ideal for selling | Phase |
|---|---|---|---|
| **Delta** | Probability (approx.) that the market reaches your strike | **0.10 – 0.15** — low chance, safe margin | ✅ Phase 1 |
| **IVR / IV Percentile** | Is current IV expensive relative to the past 52 weeks? | **Above 50** — IV is elevated, premium is rich | ✅ Phase 1 (ATM-IV rank, active ~30d in) |
| **Max Pain** | Strike where the most option buyers lose money; market tends to drift here by expiry | Sell **beyond** max pain — extra buffer against pin risk | ✅ Phase 1 |
| **PCR (Put-Call Ratio)** | Market sentiment: > 1.0 = more puts = bearish lean; < 1.0 = bullish lean | **Near 1.0** — sideways / balanced = ideal for selling both sides | ✅ Phase 1 |
| **OI (Open Interest)** | Liquidity check + where big players sit; high call OI = resistance, high put OI = support | OI ≥ 500 contracts; sell at/beyond high-OI walls | ✅ Phase 1 |
| **ATM IV** | Current volatility at the money | Higher = more premium available — shown in report | ✅ Phase 1 (info) |
| **RSI (14)** | Momentum oscillator | **40 – 60** = neutral / sideways = ideal for option selling | 🔜 Phase 2 |
| **MA (200-day)** | Long-term trend direction | Spot above 200 MA = uptrend; bias sells farther OTM | 🔜 Phase 2 |
| **Support & Resistance** | Key price walls on the weekly chart | Sell call above resistance, sell put below support | 🔜 Phase 2 |

---

## The 3 Core Methods

| Method | What it measures | Rule |
|---|---|---|
| **Std Deviation / Distance** | Expected price range for the expiry | Strike must be **beyond 350 pts** from spot |
| **IVR** | Is IV historically high? | **Above 50** = premium is expensive = good time to sell |
| **Delta** | Probability of strike being hit | **Below 0.15** = strike is sufficiently out-of-the-money |

All three must be satisfied (or explicitly noted as a risk flag) before a strike is recommended.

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
- Sell call at ₹85 → SL at ₹170
- Sell put at ₹72 → SL at ₹144

Always include the SL level in the report.

---

## SKIP TODAY conditions (document the reason clearly)

**Phase 1 (active):**
- No strike clears distance ≥ 350 pts AND delta 0.10–0.15 AND LTP ≥ ₹80 AND OI ≥ 500 simultaneously
- IVR < 30 — very low IV, premium too thin to justify the risk even if strike looks ok
- PCR extreme (< 0.6 or > 1.5) — market is heavily one-sided, don't sell both sides
- Major event risk (RBI policy, budget, global shock) — skip or reduce size

**Phase 2 (once indicators are live):**
- Market in strong trend (RSI > 70 or < 30) — directional risk too high for naked selling
- Spot far from 200 MA with momentum — promotes hard directional move risk

---

## Data source (automated)

All data is fetched via `scripts/india/groww_client.py` wrapping the **Groww Trading API**
(`growwapi` SDK; auth = TOTP flow). The option chain call returns OI, LTP, delta, IV, and spot
together. PCR is computed from chain OI (`sum(put_oi)/sum(call_oi)`). No manual lookup required.
