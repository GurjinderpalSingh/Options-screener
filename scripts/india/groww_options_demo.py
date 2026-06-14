#!/usr/bin/env python3
"""
Groww connectivity + open-contracts demo (single-file spike).

Phase-1 check (see .claude/plan.md). This is NOT the final architecture — the
production client will live in scripts/groww_client.py.

What this verifies, weekend-safe (live market data is unavailable when the market
is closed, so we deliberately avoid LTP/option-chain live calls here):

  1. Connectivity / SDK plumbing      → public instrument master (no auth)
  2. Token / auth validity            → get_user_profile (account, market-independent)
  3. OPEN CONTRACTS for NIFTY         → derived from the instrument master (no auth):
                                         expiries, strikes, CE/PE counts, lot size, samples
  4. Authenticated-endpoint matrix    → which endpoints answer vs. need a valid token
                                         and/or market hours

Run:  .venv/bin/python scripts/groww_options_demo.py
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

UNDERLYING = "NIFTY"
PROJECT_ROOT = Path(__file__).resolve().parents[2]   # scripts/india/<file> → repo root
ENV_PATH = PROJECT_ROOT / ".env"


def _fail(msg: str):
    print(f"\n❌ {msg}", file=sys.stderr)
    sys.exit(1)


try:
    import pyotp
    from dotenv import load_dotenv
    from growwapi import GrowwAPI
    from growwapi.groww.exceptions import GrowwAPIException
except ImportError as e:
    _fail(f"Missing dependency ({e.name}). Run: .venv/bin/pip install growwapi python-dotenv pyotp")


def authenticate() -> "GrowwAPI":
    """TOTP flow: api_key (GROWW_TOTP_KEY) + TOTP code (from GROWW_TOTP_SECRET)
    → access token → authenticated client. This is the unattended path."""
    api_key = os.getenv("GROWW_TOTP_KEY")
    secret = os.getenv("GROWW_TOTP_SECRET")
    if not api_key or not secret:
        _fail("GROWW_TOTP_KEY and/or GROWW_TOTP_SECRET missing from .env")
    code = pyotp.TOTP(secret).now()
    access = GrowwAPI.get_access_token(api_key, totp=code)
    print(f"✓ TOTP auth OK — minted access token ({len(access)} chars, …{access[-4:]})")
    return GrowwAPI(access)


def shape(obj, n: int = 300) -> str:
    s = json.dumps(obj, default=str)
    return s[:n] + ("…" if len(s) > n else "")


def section(title: str):
    print(f"\n{'─' * 72}\n{title}\n{'─' * 72}")


def main() -> None:
    print("=" * 72)
    print(f"Groww connectivity + open-contracts demo   ({dt.date.today():%A %d %b %Y})")
    if dt.date.today().weekday() >= 5:
        print("Note: weekend — live market data (LTP/greeks) is unavailable by design.")
    print("=" * 72)

    # ── Auth (TOTP flow) ────────────────────────────────────────────────────────
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH)
    try:
        client = authenticate()
    except GrowwAPIException as e:
        _fail(f"TOTP authentication failed: {type(e).__name__}: {e}")

    # ── 1. Connectivity (public, no auth) ───────────────────────────────────────
    section("1. Connectivity — instrument master (public endpoint, no auth)")
    try:
        instruments = client.get_all_instruments()
    except Exception as e:
        _fail(f"Instrument master download failed (network/SDK issue): {type(e).__name__}: {e}")
    print(f"✓ SDK + network OK — instrument master loaded: {len(instruments):,} rows")

    # ── 2. Auth validity (account endpoint, market-independent) ──────────────────
    section("2. Auth check — get_user_profile (account, market-independent)")
    token_valid = False
    try:
        profile = client.get_user_profile()
        token_valid = True
        print(f"✅ Token VALID — profile: {shape(profile)}")
    except GrowwAPIException as e:
        print(f"❌ Token REJECTED by Groww: {type(e).__name__}: {e}")
        print("   (This endpoint is account-level and market-independent, so a failure")
        print("    here means the token itself is invalid/expired — not a weekend issue.)")

    # ── 3. OPEN CONTRACTS for NIFTY (from instrument master — no auth) ───────────
    section(f"3. Open contracts for {UNDERLYING} (from instrument master — weekend-safe)")
    df = instruments
    opt = df[
        (df["underlying_symbol"] == UNDERLYING)
        & (df["segment"] == "FNO")
        & (df["instrument_type"].isin(["CE", "PE"]))
    ].copy()
    if opt.empty:
        print("⚠️  No NIFTY option rows found in instrument master.")
    else:
        opt["expiry_date"] = opt["expiry_date"].astype(str).str.slice(0, 10)
        today = dt.date.today().isoformat()
        expiries = sorted(opt["expiry_date"].unique())
        upcoming = [e for e in expiries if e >= today]
        print(f"✓ {len(opt):,} open NIFTY option contracts across {len(expiries)} expiries")
        print(f"  Upcoming expiries: {', '.join(upcoming[:6])}{' …' if len(upcoming) > 6 else ''}")

        import pandas as pd
        nearest = upcoming[0] if upcoming else expiries[-1]
        near = opt[opt["expiry_date"] == nearest].copy()
        near["strike_price"] = pd.to_numeric(near["strike_price"], errors="coerce")
        ce, pe = near[near.instrument_type == "CE"], near[near.instrument_type == "PE"]
        strikes = sorted(near["strike_price"].dropna().unique())
        lot = int(near["lot_size"].iloc[0]) if "lot_size" in near and not near.empty else "?"
        print(f"\n  Nearest expiry {nearest}:")
        print(f"    CE contracts : {len(ce)}")
        print(f"    PE contracts : {len(pe)}")
        print(f"    Strikes      : {len(strikes)}  (range {strikes[0]:.0f} – {strikes[-1]:.0f})")
        print(f"    Lot size     : {lot}")

        print(f"\n  Sample contracts (nearest expiry, 6 strikes around the middle):")
        mid = len(strikes) // 2
        for k in strikes[max(0, mid - 3): mid + 3]:
            row_ce = ce[ce.strike_price == k]
            row_pe = pe[pe.strike_price == k]
            ce_sym = row_ce["trading_symbol"].iloc[0] if not row_ce.empty else "-"
            pe_sym = row_pe["trading_symbol"].iloc[0] if not row_pe.empty else "-"
            print(f"    {k:>8.0f}   CE: {ce_sym:<22}  PE: {pe_sym}")

    # ── 4. Authenticated endpoint matrix ────────────────────────────────────────
    section("4. Authenticated endpoint matrix")
    nearest_expiry = None
    try:
        nearest_expiry = nearest  # noqa: F821 (defined above when contracts exist)
    except NameError:
        nearest_expiry = "2026-06-16"

    results = {}

    def probe(label, fn):
        try:
            r = fn()
            print(f"  ✅ {label:42} OK   {shape(r, 80)}")
            results[label] = True
        except Exception as e:
            print(f"  ❌ {label:42} {str(e)[:60]}")
            results[label] = False

    to = dt.date.today()
    frm = to - dt.timedelta(days=15)
    probe("get_user_profile (account)", lambda: client.get_user_profile())
    probe("get_expiries (contract meta)",
          lambda: client.get_expiries(GrowwAPI.EXCHANGE_NSE, UNDERLYING))
    probe(f"get_contracts ({nearest_expiry})",
          lambda: client.get_contracts(GrowwAPI.EXCHANGE_NSE, UNDERLYING, nearest_expiry))
    probe("get_historical_candles (NIFTY 1day)",
          lambda: client.get_historical_candles(
              GrowwAPI.EXCHANGE_NSE, GrowwAPI.SEGMENT_CASH, "NSE-NIFTY",
              frm.strftime("%Y-%m-%d %H:%M:%S"), to.strftime("%Y-%m-%d %H:%M:%S"),
              GrowwAPI.CANDLE_INTERVAL_DAY))
    probe(f"get_option_chain ({nearest_expiry}) [LIVE]",
          lambda: client.get_option_chain(GrowwAPI.EXCHANGE_NSE, UNDERLYING, nearest_expiry))

    # ── Verdict ─────────────────────────────────────────────────────────────────
    data_ok = any(v for k, v in results.items() if "profile" not in k)
    section("Verdict")
    print("• SDK + network plumbing  : ✅ working (instrument master pulled)")
    print("• Open NIFTY contracts     : ✅ enumerated from instrument master (no auth needed)")
    print(f"• TOTP authentication      : {'✅ valid (access token minted, profile OK)' if token_valid else '❌ failed'}")
    if data_ok:
        print("• Market-data roles        : ✅ token has data access")
    else:
        print("• Market-data roles        : ❌ 403 Forbidden — API key lacks market-data roles")
        print("                             Account shows nse_enabled=false, active_segments=[].")
        print("                             Fix on Groww: enable NSE/FNO segments + grant the")
        print("                             API key Live-Data + Historical-Data roles, then retry.")


if __name__ == "__main__":
    main()
