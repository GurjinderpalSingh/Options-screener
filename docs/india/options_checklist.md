# Options Selling Checklist

## Pre-Trade Checks
- [ ] Strike is 350+ points away from current price
- [ ] IVR is above 50
- [ ] Delta is below 0.15
- [ ] Premium is minimum ₹50 / $1
- [ ] Stop loss set at 2x premium collected

---

## All Signals — What They Mean & Ideal Value

| Signal | What it Means | Ideal for Selling |
|---|---|---|
| **Delta** | Probability of market hitting your strike | 0.10 - 0.15 (10-15% chance) |
| **IVR / IV Percentile** | Is premium expensive vs past 1 year | Above 50 = expensive = good to sell |
| **Max Pain** | Price where most option buyers lose — market drifts here on expiry | Sell your strikes beyond max pain |
| **PCR (Put Call Ratio)** | Market mood — above 1 = bearish, below 1 = bullish | Near 1.0 = sideways = ideal for selling both sides |
| **OI (Open Interest)** | Where big players have placed bets — high call OI = resistance, high put OI = support | Sell at or beyond high OI strikes |
| **Support & Resistance** | Strong price walls on weekly chart — market struggles to cross these | Sell call above resistance, sell put below support |
| **ATM IV** | Current volatility at the money strike | Higher = more premium available |

---

## The 3 Core Methods

| Method | What it Measures | Rule |
|---|---|---|
| **Std Deviation** | Expected price range | Sell beyond 350 pts |
| **IVR** | Is IV historically high? | Above 50 = sell |
| **Delta** | Chance of hitting strike | Below 0.15 = safe |

## Strike Selection
- **Sell Call** → strike above current price + beyond resistance + beyond max pain
- **Sell Put** → strike below current price + beyond support + beyond max pain

---

## Data Platforms (US Market)

| Platform | Get | Link |
|---|---|---|
| **Tastytrade** | IV, IVR, Delta, Chain | tastytrade.com |
| **OptionStrat** | Greeks, P&L model | optionstrat.com |
| **Polygon.io** | API for all data | polygon.io |

## Data Platforms (India)

| Platform | Get | Link |
|---|---|---|
| **NSE Website** | Option Chain, OI, Delta | nseindia.com |
| **Sensibull** | IVR, Greeks, PCR | sensibull.com |
| **Opstra** | IVR, Max Pain, Free | opstra.definedge.com |

## Claude Integration
- **tasty-agent MCP** → connects Tastytrade to Claude
- Ask Claude: *"What is IVR for SPY?"* or *"Show 0.15 delta strikes"*
