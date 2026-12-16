---
name: saturation-curves
description: >-
  Build the Saturation Curve Tracker report: per-channel saturation curves
  with the current spend position, percent saturated and remaining headroom,
  built from the Recast spend response curves and written as one
  self-contained, branded HTML file. Use when the user asks to build or run
  the Saturation Curves report or tracker for a Recast client and KPI. It runs
  a local Python script (stdlib only) against the Recast API and needs a
  RECAST_PAT; it is not for ad-hoc saturation or response-curve questions,
  which the Recast MCP answers.
---

# Recast Saturation Curve Tracker Skill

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
- "Build the saturation curve tracker for [client]"
- "Run saturation curves on my Recast model"
- Drops a Recast client_slug + asks for saturation curves

## Setup (only required once)

1. The Recast plugin is installed
2. `RECAST_PAT=gr_...` is set in the environment (in Claude Code, `~/.claude/settings.json` under `env`, like the plugin's other API skills) or in a `.env` file in the folder the script runs from. The environment variable wins.

If `RECAST_PAT` is not set or `.env` contains the placeholder token, tell the user:

> Before I can run this, you need to set `RECAST_PAT` in your environment, or put it in `.env` in this folder (copy `<skill_dir>/assets/.env.example` and paste your token after `RECAST_PAT=`). Do NOT paste the token in this chat — I never need to see it.

## Before you build

- Needs Python 3.10 or later (`python3 --version`). Standard library only, no `pip install`.
- A fresh pull takes about 2-4 minutes. Downloaded CSVs are cached in `./data/` in the working folder, so re-runs are nearly instant. Add `--rebuild` to force a fresh pull.
- First-time setup: the Recast API requires each report type to have been run at least once from the Recast UI. On an account that has never used this report, the build fails with a 422 mentioning `report_type`. Fix: open the Recast app, run a Spend Response Curves report once, then re-run the build.

## API token rules — non-negotiable

- **NEVER ask the user to paste the token into chat.**
- **NEVER save the token to memory or any persistent store.**
- **NEVER echo the token back in any message.**
- **NEVER write the token to `config.json` or any tracked file.**
- **NEVER create, edit, or print `.env` contents; the user owns that file.**
- If the user accidentally pastes the token in chat: tell them to regenerate it immediately, put the new one in their environment or `.env`, and proceed.

`build.py` reads the token from the environment or `.env` directly. You never need to see or handle the token yourself.

## Intake — three questions

Use AskUserQuestion. Group when possible.

Do not ask for the API token. Tell the user to keep the token in their environment or `.env` and never paste it into chat. Create or edit only the user-owned config JSON, never `.env` contents or tracked files containing the token.

**Round 1 — client & KPI**
1. **Client slug** — "Which Recast client are we building this for? Use the slug from the Recast URL between `/clients/` and `/dashboards/`."
2. **KPI** — "Which KPI? Exact case-sensitive name as it appears in the Recast app."

**Round 2 — brand**
3. **Brand name** — "Brand name to show in the top-right of the report."
4. **Primary color** — "Brand primary color (hex). Defaults to Recast coral `#E37C65` if you skip."

## Preflight check (run this first)

Before the full build, validate the setup:

```bash
python3 <skill_dir>/scripts/build.py <their-config.json> --check
```

Read-only: confirms the token, KPI, deployment, and template, and prints a
plain-language error if anything is off. The check never prints the token. If
it passes, proceed to the build.

## Build step

Write the config to a user-owned JSON file in the working folder (e.g., `their-client.json`; `<skill_dir>/assets/config.example.json` shows the format):

```json
{
  "client_slug": "<client slug>",
  "kpi_name": "<KPI name>",
  "brand": {
    "name": "<brand name>",
    "primary_color": "<hex>",
    "accent_color": "#161614"
  },
  "output_path": "./saturation-curves.html",
  "data_dir": "./data",
  "spend_window_days": 7
}
```

Run:

```bash
python3 <skill_dir>/scripts/build.py <their-client.json>
```

Report progress to the user as each stage completes. When done, tell them:
1. Where the file is (`saturation-curves.html` in the working folder)
2. How to open it (`open saturation-curves.html`)
3. That it's a single self-contained HTML file they can host anywhere

## Failure modes

| Symptom | Response |
|---|---|
| `RECAST_PAT is not set` | User hasn't set the token in their environment or `.env`. Tell them to set it or copy `<skill_dir>/assets/.env.example` and edit. |
| `401 Unauthorized` | Token rejected. Ask them to regenerate in the Recast app and update their environment or `.env`. |
| `KPI 'X' not found` | Echo the list of available KPIs from the error message. Ask them to confirm exact spelling. |
| `Report polling timed out` | Re-run. Recast backend occasionally drops queued jobs. |
| `No curve data returned` | Confirm the model has channels with spend in the chosen window. May need to extend `spend_window_days`. |
| 422 `is not a supported report_type` | This report type has never been run for this client | Tell the user to run a Spend Response Curves report once from the Recast UI, then re-run the build. |
| `KPI '...' has no depvars` | Model inactive or KPI has no deployment | Ask the user to confirm the model is active in the Recast app. |
| `No spend channels returned` | Model deployment has no active channels. Confirm the Recast model is healthy in the app. |
| Output HTML opens blank | Corrupted cached CSV. Delete `./data/` and re-run with `--rebuild`. |

## What this skill does NOT do

- Modify any file in `<skill_dir>` (edits to the script or template go on a copy outside it, since the plugin folder is replaced on update)
- Cache anything outside `./data/` in the working folder
- Touch any file outside the working folder

Stay scoped to running the build. If the user asks for layout changes, point them to `<skill_dir>/references/customize.md`.
