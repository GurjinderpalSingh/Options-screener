Run the US / SPY options-selling screen for today.

Load and follow the full workflow in `.claude/skills/us-options-screen/SKILL.md` exactly —
all 10 steps in sequence:

1. Trading-day guard (weekend / NYSE holiday → exit cleanly)
2. Fetch option chain + Greeks + native IVR via `scripts/us/tastytrade_client.py` (session login)
3. Compute max pain via `scripts/us/` (IVR is native — no IVR script needed)
4. Apply hard filters from `.claude/skills/us-options-screen/checklist.md`
5. Score surviving strikes using `.claude/skills/us-options-screen/scoring-weights.yaml`
6. Pick top CALL + top PUT, or output SKIP TODAY with reason
7. Write plain-English rationale for each recommendation
8. Build report (`scripts/us/report_builder.py`) and send to Telegram (`scripts/us/notify.py`)
9. Persist ATM IV + IVR + report to `data/us/history.db`
10. Log a one-line run summary

Use $ARGUMENTS to override the underlying (default SPY) or expiry date (YYYY-MM-DD) if provided.
Otherwise resolve the nearest unexpired weekly expiry automatically.

Hard constraints: read-only with respect to the broker (no orders); secrets from `.env` only.
