---
name: whitelabel-insights
description: >-
  Build the Whitelabel Insights report: a full Recast Insights dashboard
  (channels, ROI, saturation curves, baseline, context variables, backtests,
  experiments) re-branded with the client's name, colors and logo, written as
  one self-contained HTML file. Use when the user asks to build or run the
  Whitelabel Insights dashboard for a Recast client and KPI. It runs a local
  Python script (stdlib only) against the Recast API and needs a RECAST_PAT;
  it is not for ad-hoc questions about the model, which the Recast MCP
  answers.
---

# Recast Whitelabel Insights Skill

Canonical agent entrypoint that runs the local `build.py` against a Recast model and produces the full Insights dashboard HTML.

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
- "Build the whitelabel insights dashboard for [client]"
- "Make a Recast Insights dashboard for [brand]"
- "Run the whitelabel-insights bundle"

## Setup (once)

1. The Recast plugin is installed
2. `RECAST_PAT=gr_...` is set in the environment (in Claude Code, `~/.claude/settings.json` under `env`, like the plugin's other API skills) or in a `.env` file in the folder the script runs from. The environment variable wins.

If `RECAST_PAT` is not set or `.env` contains the placeholder token, tell the user:

> Before I can run this, you need to set `RECAST_PAT` in your environment, or put it in `.env` in this folder (copy `<skill_dir>/assets/.env.example` and paste your token after `RECAST_PAT=`). Do NOT paste the token in this chat — I never need to see it.

## Before you build

- Needs Python 3.10 or later (`python3 --version`). Standard library only, no `pip install`.
- A fresh pull takes about 7-12 minutes. Downloaded CSVs are cached in `./data/` in the working folder, so re-runs are nearly instant. Add `--rebuild` to force a fresh pull.
- First-time setup: the Recast API requires each report type to have been run at least once from the Recast UI. On an account that has never used this report, the build fails with a 422 mentioning `report_type`. Fix: open the Recast app, run each report type this skill uses (at minimum Insights Overview, Marketing vs. Baseline and Spend Response Curves) once, then re-run the build.

## API token rules — non-negotiable

- **NEVER ask the user to paste the token into chat.**
- **NEVER save the token to memory or any persistent store.**
- **NEVER echo the token back in any message.**
- **NEVER write the token to `config.json` or any tracked file.**
- **NEVER create, edit, or print `.env` contents; the user owns that file.**
- If the user accidentally pastes the token in chat: tell them to regenerate it immediately, put the new one in their environment or `.env`, and proceed.

## Intake — three rounds

Use AskUserQuestion. Group when possible.

Do not ask for the API token. Tell the user to keep the token in their environment or `.env` and never paste it into chat. Create or edit only the user-owned config JSON, never `.env` contents or tracked files containing the token.

**Round 1 — Client & KPI**
1. Client slug from the Recast URL between `/clients/` and `/dashboards/`
2. KPI name (case-sensitive)

**Round 2 — Brand**
3. Brand name
4. Brand tagline (e.g., "Analytics", "Intelligence")
5. Logo path (SVG preferred, optional; a file in the working folder)
6. Primary color (hex)
7. Accent color (hex, optional)

**Round 3 — User pill**
8. Display name in the top-right user pill (e.g., team name, CMO name). Required: it is saved as `user.name`.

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

Report progress as each phase completes:
- Discovery (~2s)
- Report firing + polling (~5-10 min — 14 reports in parallel)
- Parsing + render (~5s)

When done, tell the user:
1. Where the file is (`whitelabel-insights.html` in the working folder)
2. How to open it (`open whitelabel-insights.html`)
3. That it's self-contained — host it anywhere

## Failure modes

| Symptom | Response |
|---|---|
| `RECAST_PAT is not set` | User hasn't set the token in their environment or `.env`. Direct them to set it or copy `<skill_dir>/assets/.env.example`. |
| `401 Unauthorized` | Token rejected. Regenerate it and update their environment or `.env`. |
| `KPI 'X' not found` | Echo the available KPIs. Ask user to confirm spelling. |
| Output says optional data is unavailable | Explain that the API did not return that optional section for this deployment. Keep the visible notice or help the user remove the optional section. |
| Polling timed out | Re-run. Backend occasionally drops queued jobs. |
| 422 `is not a supported report_type` | This report type has never been run for this client | Tell the user to run each report type this bundle uses (at minimum Insights Overview, Marketing vs. Baseline, and Spend Response Curves) once from the Recast UI, then re-run the build. |
| `KPI '...' has no depvars` | Model inactive or KPI has no deployment | Ask the user to confirm the model is active in the Recast app. |
| Output HTML opens blank | Corrupted cached CSV. Delete `./data/` and re-run with `--rebuild`. |

## What this skill does NOT do

- Modify any file in `<skill_dir>` (edits to the script or template go on a copy outside it, since the plugin folder is replaced on update)
- Cache anything outside `./data/` in the working folder
- Touch files outside the working folder
- Paste, echo, or persist the API token

Stay scoped to running the build. For layout changes, point users to `<skill_dir>/references/customize.md`.
