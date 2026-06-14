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

A daily options-selling screener for **two markets** — India (NIFTY via Groww) and US (SPY via
Tastytrade). Each weekday morning, per market, it fetches live options data, applies the selling
rules, scores strikes, and delivers a recommendation (or a "SKIP TODAY" call) to Telegram. The two
markets are **fully isolated** — separate skills, scripts, schedules, and data stores.

- **Build plan:** [.claude/plan.md](.claude/plan.md)
- **Architecture:** [docs/architecture.md](docs/architecture.md)
- **Rules:** [india](docs/india/options_checklist.md) · [us](docs/us/options_checklist.md)
- **Skills:** [india-options-screen](.claude/skills/india-options-screen/) ·
  [us-options-screen](.claude/skills/us-options-screen/)

## Core design (read the docs for detail)

- **One data source per market.** India: **Groww Trading API** (`growwapi`) — `get_option_chain()`
  returns OI/LTP/volume + Greeks + spot in one call. US: **Tastytrade API** (`tastytrade`) — chain +
  Greeks via dxfeed stream + **native IV Rank**. PCR computed from chain OI both markets.
- **Network in one module per market.** `scripts/india/groww_client.py` and
  `scripts/us/tastytrade_client.py` are the only code touching the network; each wraps its SDK.
  Everything else is pure, unit-tested compute. **Fully duplicated per market — no shared package.**
- **Auth.** India: **Groww TOTP flow** (`GROWW_TOTP_KEY` + `GROWW_TOTP_SECRET` → `pyotp` code →
  `get_access_token()`, minted each run; needs F&O segment + data roles). US: Tastytrade session login.
- **Skill = orchestration + judgment.** One skill per market sequences the run, applies the rules,
  writes the narrative, makes the skip/no-skip call.
- **Local-first.** launchd per market: India 04:00 UTC (09:30 IST); US 09:30 ET.
- **IVR:** US is native (Tastytrade, day one); India bootstraps ATM-IV rank over ~30 days.

## Hard constraints

- **Read-only with respect to both brokers.** This system screens and reports only. It must
  **never** place, modify, or cancel orders. Do not call any order endpoints.
- **Secrets live only in `.env`** (git-ignored): Telegram bot token + chat id; Groww
  `GROWW_TOTP_KEY`/`GROWW_TOTP_SECRET`; Tastytrade `TASTYTRADE_USERNAME`/`TASTYTRADE_PASSWORD`.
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

- Compute lives in `scripts/india/` and `scripts/us/` as pure functions; tests in `tests/india/`
  and `tests/us/`. Markets are fully duplicated — keep them isolated, no shared package.
- Only the per-market clients (`scripts/india/groww_client.py`, `scripts/us/tastytrade_client.py`)
  perform I/O.
- Keep changes aligned with the phased roadmap in [.claude/plan.md](.claude/plan.md).
