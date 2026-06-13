# CLAUDE.md

Guidance for Claude when working in this repository.

---

## ⚠️ Universal workflow rule — review before editing

**Before making ANY edit to this project, you MUST:**

1. **Read the plan** — `.claude/plan.md` (the build plan) and `docs/architecture.md` (the system
   design). These are the source of truth for how this project is structured and why.
2. **Review the change or flow WITH the user** — describe what you intend to change (or the
   flow you intend to follow), in plain terms, and how it fits the plan.
3. **Wait for the user's confirmation.** Only AFTER the user has reviewed and agreed do you
   make the edit.

Do **not** edit code, docs, config, or any file until the above three steps are complete.
If a request seems to require an edit, first read the plan, then surface the proposed
change/flow for review — never jump straight to editing.

This rule applies to every edit, large or small, unless the user explicitly tells you to skip
the review for a specific change.

---

## What this project is

A daily NIFTY options-selling screener. Each weekday morning it fetches live options data,
applies the selling rules in [options_checklist.md](docs/options_checklist.md), scores strikes, and
delivers a recommendation (or a "SKIP TODAY" call) to Telegram.

- **Build plan:** [.claude/plan.md](.claude/plan.md)
- **Architecture:** [docs/architecture.md](docs/architecture.md)
- **Trading rules:** [docs/options_checklist.md](docs/options_checklist.md)
- **Skill:** [.claude/skills/options-selling-rules/](.claude/skills/options-selling-rules/)

## Core design (read the docs for detail)

- **Single data source: Groww Trading API.** `get_option_chain()` returns market data
  (LTP, OI, volume) **and** Greeks (delta/gamma/theta/vega/IV) **plus** spot per strike in one
  call. PCR computed from chain OI (1 line). No strike-merge, no Black-Scholes.
- **Network in one module.** `scripts/groww_client.py` wraps the **official `growwapi` SDK**
  and is the only code that touches the network (option chain + historical candles).
  Auth is a permanent API key — no daily token refresh, no TOTP. Everything else is pure,
  unit-tested compute.
- **Skill = orchestration + judgment.** The `options-selling-rules` skill sequences the run,
  applies the rules, writes the narrative, and makes the skip/no-skip call.
- **Local-first.** Runs on the Mac via launchd (04:00 UTC = 09:30 IST, weekdays).
- **IVR:** India VIX 52-week percentile proxy now; true per-strike IVR once ATM-IV history
  accrues in SQLite.

## Hard constraints

- **Read-only with respect to the broker.** This system screens and reports only. It must
  **never** place, modify, or cancel orders. Do not call any order endpoints.
- **Secrets live only in `.env`** (git-ignored): Telegram bot token + chat id; Groww API key.
  `.env.example` holds placeholders only. Never commit secrets or write them into tracked files.
- **`data/` and `logs/` are git-ignored** (account-linked data).

## Git workflow

- **`main` is always stable.** Never commit directly to `main`.
- **One feature branch at a time.** Complete the current feature and merge it into `main`
  before creating the next branch. There must never be more than one active feature branch.
- **Branch from `main`** for every new feature:
  ```
  git checkout main && git pull origin main
  git checkout -b feature/<short-description>
  ```
  Naming convention: `feature/<short-description>` — e.g. `feature/groww-client`,
  `feature/compute-scripts`, `feature/skill-persistence`, `feature/scheduling`.
- **Always sync with main before committing or pushing.** Before every commit (and always
  before pushing), pull the latest `main` and rebase the feature branch onto it:
  ```
  git fetch origin
  git rebase origin/main
  ```
  If conflicts arise, resolve them before continuing. This keeps history linear and ensures
  the feature branch never drifts far from `main`.
- **Merge and close** when the feature is complete:
  ```
  git fetch origin && git rebase origin/main   # final sync
  git checkout main && git merge feature/<name>
  git push origin main
  git branch -d feature/<name> && git push origin --delete feature/<name>
  ```
- **Check before branching.** Always run `git branch -a` to confirm no feature branch is
  already open before creating a new one.

## Conventions

- Compute lives in `scripts/` as pure functions with tests in `tests/`.
- Only `scripts/groww_client.py` performs I/O.
- Keep changes aligned with the phased roadmap in [.claude/plan.md](.claude/plan.md).
