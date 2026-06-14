Run the India / NIFTY options-selling screen for today.

Load and follow the full workflow in `.claude/skills/india-options-screen/SKILL.md` exactly —
all 10 steps in sequence:

1. Trading-day guard (weekend / NSE holiday → exit cleanly)
2. Fetch option chain via `scripts/india/groww_client.py` (Groww TOTP auth)
3. Compute IVR + max pain via `scripts/india/`
4. Apply hard filters from `.claude/skills/india-options-screen/checklist.md`
5. Score surviving strikes using `.claude/skills/india-options-screen/scoring-weights.yaml`
6. Pick top CALL + top PUT, or output SKIP TODAY with reason
7. Write plain-English rationale for each recommendation
8. Build report (`scripts/india/report_builder.py`) and send to Telegram (`scripts/india/notify.py`)
9. Persist ATM IV + report to `data/india/history.db`
10. Log a one-line run summary

Use $ARGUMENTS to override the expiry date if provided (format: YYYY-MM-DD). Otherwise resolve
the nearest unexpired weekly NIFTY expiry automatically.

Hard constraints: read-only with respect to the broker (no orders); secrets from `.env` only.
