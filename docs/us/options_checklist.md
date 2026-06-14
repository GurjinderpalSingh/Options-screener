# US Options Selling Checklist (reference)

Reference rules for the US market screen. The operational source of truth is
[.claude/skills/us-options-screen/](../../.claude/skills/us-options-screen/).

## Pre-Trade Checks
- [ ] Delta is below 0.15 (ideal 0.10–0.15) — also the distance gate
- [ ] IVR is above 50 (native from Tastytrade)
- [ ] Premium (mid) is minimum $1.00
- [ ] Open interest ≥ 500 contracts (liquidity)
- [ ] Stop loss set at 2× premium collected

---

## Signals — What They Mean & Ideal Value

| Signal | What it Means | Ideal for Selling |
|---|---|---|
| **Delta** | Probability of price hitting your strike | 0.10 – 0.15 |
| **IVR / IV Percentile** | Is premium expensive vs past year | Above 50 = expensive = good to sell |
| **Max Pain** | Strike where most buyers lose; price drifts here by expiry | Sell beyond max pain |
| **PCR (Put-Call Ratio)** | Market mood (>1 bearish, <1 bullish) | Near 1.0 = sideways = ideal for both sides |
| **OI (Open Interest)** | Where big players sit; liquidity | Sell at/beyond high-OI walls |
| **ATM IV** | At-the-money volatility | Higher = more premium |

---

## Distance — delta, not points

US uses **delta + expected move (1 standard deviation)** instead of a fixed point gap. A
0.10–0.15 delta strike already sits ~1+ SD out of the money. (SPY's absolute price varies, so a
fixed "X points" rule doesn't transfer from NIFTY — delta normalises it.)

## Strike Selection
- **Sell Call** → strike above price + beyond resistance + beyond max pain
- **Sell Put** → strike below price + beyond support + beyond max pain

---

## Data Platforms (US Market)

| Platform | Get | Link |
|---|---|---|
| **Tastytrade** (in use) | IV, **IVR native**, Greeks, Chain | tastytrade.com |
| OptionStrat | Greeks, P&L model | optionstrat.com |
| Polygon.io | REST snapshot: Greeks/IV/OI (compute IVR) | polygon.io |
| ThetaData | Historical Greeks/IV (backtest) | thetadata.net |

Automated via `scripts/us/tastytrade_client.py` (`tastytrade` SDK). Contract multiplier 100×;
prices in USD.
