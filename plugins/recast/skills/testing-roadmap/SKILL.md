---
name: testing-roadmap
description: >-
  Build the Testing Roadmap report: it plots each channel's modeled
  uncertainty against its current spend and ranks lift-test candidates (high
  spend and high uncertainty first), optionally with the user's prior test
  history, as one self-contained, branded HTML file. Use when the user asks to
  build or run the Testing Roadmap report for a Recast client and KPI. It runs
  a local Python script (stdlib only) against the Recast API and needs a
  RECAST_PAT; it is not for ad-hoc questions about what to test, which the
  Recast MCP answers.
---

# Recast Recast-Driven Experimentation Roadmap Skill

Canonical agent entrypoint that runs the local `build.py` against a Recast model and produces the report HTML.

**This is the canonical agent entrypoint for guided builds.** The CLI command `python3 <skill_dir>/scripts/build.py my-config.json` does the same thing. Use the skill if you want a guided, interactive flow.

`<skill_dir>` below is this skill's folder (the directory containing this SKILL.md). Run commands from the user's own working folder.

## Official Recast API docs

If API behavior is unclear, consult the official docs before changing endpoint paths, authentication, polling, or response parsing:

- Recast API authentication and tokens: https://docs.getrecast.com/docs/the-recast-api
- Optimizer API: https://docs.getrecast.com/docs/the-optimizer-api
- Forecaster API: https://docs.getrecast.com/docs/the-forecaster-api
- Spend Forecasting API: https://docs.getrecast.com/docs/spend-forecasting-api
- Helper endpoints: https://docs.getrecast.com/docs/helper-endpoints
- Insights API: https://docs.getrecast.com/docs/the-insights-api
- API FAQ: https://docs.getrecast.com/docs/api-faq
- Client-facing API reference: https://app.getrecast.com/api-docs/index.html

## When to invoke

User says any of:
- "Build the Recast-Driven Experimentation Roadmap for [client]"
- "Run the Recast-Driven Experimentation Roadmap on my Recast model"

## Setup (only required once)

1. The Recast plugin is installed
2. `RECAST_PAT=gr_...` is set in the environment (in Claude Code, `~/.claude/settings.json` under `env`, like the plugin's other API skills) or in a `.env` file in the folder the script runs from. The environment variable wins.

If `RECAST_PAT` is not set or `.env` contains the placeholder token, tell the user:

> Before I can run this, you need to set `RECAST_PAT` in your environment, or put it in `.env` in this folder (copy `<skill_dir>/assets/.env.example` and paste your token after `RECAST_PAT=`). Do NOT paste the token in this chat — I never need to see it.

## Before you build

- Needs Python 3.10 or later (`python3 --version`). Standard library only, no `pip install`.
- A fresh pull takes about 3-5 minutes. Downloaded CSVs are cached in `./data/` in the working folder, so re-runs are nearly instant. Add `--rebuild` to force a fresh pull.
- First-time setup: the Recast API requires each report type to have been run at least once from the Recast UI. On an account that has never used this report, the build fails with a 422 mentioning `report_type`. Fix: open the Recast app, run an Insights Overview report once, then re-run the build.

## API token rules — non-negotiable

- **NEVER ask the user to paste the token into chat.**
- **NEVER save the token to memory or any persistent store.**
- **NEVER echo the token back in any message.**
- **NEVER write the token to `config.json` or any tracked file.**
- **NEVER create, edit, or print `.env` contents; the user owns that file.**
- If the user accidentally pastes the token in chat: tell them to regenerate it immediately, put the new one in their environment or `.env`, and proceed.

`build.py` reads the token from the environment or `.env` directly. You never need to see or handle the token yourself.

## Intake

Use AskUserQuestion. Group when possible.

Do not ask for the API token. Tell the user to keep the token in their environment or `.env` and never paste it into chat. Create or edit only the user-owned config JSON, never `.env` contents or tracked files containing the token.

1. **Client slug** — "Which Recast client are we building this for? Use the slug from the Recast URL between `/clients/` and `/dashboards/`."
2. **KPI** — "Which KPI? Exact case-sensitive name as in the Recast app."
3. **Brand name + primary color (hex)** — "Brand name and primary hex color for the report."
4. **Prior lift tests** (optional) — "A CSV of past lift tests with the columns `channel,label,test_type,window,measured,modeled,outcome,note`." Keep it in the working folder and set `"experiments_csv": "./experiments.csv"` in the config (the path is relative to the working folder). Without it, the "Recent lift tests" section is omitted.

## Preflight check (run this first)

Before the full build, validate the setup:

```bash
python3 <skill_dir>/scripts/build.py <their-config.json> --check
```

Read-only: confirms the token, KPI, deployment, and template, and prints a
plain-language error if anything is off. The check never prints the token. If
it passes, proceed to the build.

## Build step

Copy `<skill_dir>/assets/config.example.json` to a user-owned JSON file in the working folder (e.g., `their-client.json`) and fill it in, then run:

```bash
python3 <skill_dir>/scripts/build.py <their-client.json>
```

Report progress to the user as each stage completes. When done, tell them where the output is (`./testing-roadmap.html` in the working folder) and that it's a single self-contained file.

## Failure modes

| Symptom | Response |
|---|---|
| `RECAST_PAT is not set` | User hasn't set the token in their environment or `.env`. Tell them to set it or copy `<skill_dir>/assets/.env.example` and edit. Never ask for the token in chat. |
| `401 Unauthorized` | Token rejected. Ask them to regenerate it in the Recast app and update their environment or `.env`. |
| `KPI '...' not found` | Echo the available KPIs from the error message. Ask them to confirm exact, case-sensitive spelling. |
| `KPI '...' has no depvars` | Model inactive or KPI has no deployment. Ask the user to confirm the model is active in the Recast app. |
| 422 `is not a supported report_type` | This report type has never been run for this client. Tell the user to run an Insights Overview report once from the Recast UI, then re-run the build. |
| `Report polling timed out` | Re-run. The Recast backend occasionally drops queued jobs. |
| Output HTML opens blank | Corrupted cached CSV. Delete `./data/` and re-run with `--rebuild`. |
| `experiments CSV not found` | `experiments_csv` points to a file that does not exist. Create the CSV, fix the path, or remove `experiments_csv` from the config. |

## What this skill does NOT do

- Modify any file in `<skill_dir>` (edits to the script or template go on a copy outside it, since the plugin folder is replaced on update)
- Cache anything outside `./data/` in the working folder
- Touch any file outside the working folder

Stay scoped to running the build.
