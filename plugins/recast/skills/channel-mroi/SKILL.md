---
name: channel-mroi
description: >-
  Build the Channel mROI (stock-picker) report: it ranks every marketing channel
  by current marginal ROI, shows week-over-week and month-over-month momentum,
  classifies each channel as Strong, Healthy or Saturating, and writes one
  self-contained, branded HTML file. Use when the user asks to build or run the
  Channel mROI report or the stock-picker view for a Recast client and KPI. It
  runs a local Python script (stdlib only) against the Recast API and needs a
  RECAST_PAT; it is not for ad-hoc ROI questions, which the Recast MCP answers.
---

# Channel mROI · Stock-Picker View

Runs a local script that fires three `compute_insights_overview` reports
(current 7 days, prior 7 days, and the 7 days ending 30 days before the model
end date), extracts per-channel mROI, ROI and spend, computes WoW and MoM
changes in mROI, classifies each channel as Strong / Healthy / Saturating, and
renders a single self-contained HTML file.

`<skill_dir>` below is this skill's folder (the directory containing this
SKILL.md). Run every command from the user's own working folder, not from
`<skill_dir>`.

## Prerequisites

- Python 3.10+ (`python3 --version`). Standard library only, no `pip install`.
- A Recast account with API access and a personal API token (see Token setup).
- Runtime is about 3-5 minutes for a fresh pull. Downloaded CSVs are cached in
  `./data/`, so re-runs are nearly instant; pass `--rebuild` to force a fresh pull.

## API token rules (non-negotiable)

- NEVER ask the user to paste the token into chat.
- NEVER save the token to memory or any persistent store.
- NEVER echo the token back in any message.
- NEVER write the token to a config JSON or any other tracked file.
- NEVER create, edit, read or print `.env` contents; the user owns that file.
- If the user accidentally pastes the token in chat: tell them to regenerate it
  immediately in the Recast app, put the new one in their environment or `.env`,
  and proceed.

The script reads the token itself. You never need to see or handle it.

## Token setup (once)

The user generates a token in the Recast app (click their email, top right, then
**Generate API token**), then provides it as `RECAST_PAT` in one of two ways:

1. Environment variable. In Claude Code, add it to `~/.claude/settings.json`
   under `env`, the same as the plugin's other API skills (see the
   `getting-started` skill).
2. A `.env` file in the folder the script is run from, containing
   `RECAST_PAT=gr_...` with no quotes (it can also hold `RECAST_API_BASE`, an https getrecast.com URL). They can copy
   `<skill_dir>/assets/.env.example` to `./.env` and edit it. Keep `.env`
   out of git, and do not add the token permanently to `~/.zshrc` or `~/.bashrc`.

The environment variable wins if both are set. Optional: `RECAST_API_BASE`
overrides the API base URL (default `https://api.getrecast.com/v1`).

If neither is set, or the value is still the placeholder, tell the user:

> Before I can run this, set `RECAST_PAT` in your environment (or in a `.env`
> file in this folder). Do NOT paste the token in this chat; I never need to see it.

## First-time setup: activate the report type

The Recast API requires each report type to have been run at least once from the
Recast UI for that client. On an account that has never used this report, the
build fails with a 422 mentioning `report_type`. Fix: the user opens the Recast
app, runs an Insights Overview report once, then the build is re-run.

## Intake

Use AskUserQuestion; group questions when possible. Do not ask for the token.

1. **Client slug**: the Recast URL path between `/clients/` and `/dashboards/`.
2. **KPI**: the exact, case-sensitive KPI name as shown in the Recast app.
3. **Brand name and primary color (hex)** for the report.

Copy `<skill_dir>/assets/config.example.json` to a user-owned file in the working
folder (for example `./my-config.json`) and fill in `client_slug`, `kpi_name`
and `brand` (`name`, `primary_color`, `accent_color`). Only create or edit that
config, never `.env`.

## Preflight check (run first)

```bash
python3 <skill_dir>/scripts/build.py my-config.json --check
```

Read-only: confirms the token, KPI, deployment and template, and prints a
plain-language error if anything is off. It never prints the token and cannot
verify report-type activation. If it passes, continue to the build.

## Build

```bash
python3 <skill_dir>/scripts/build.py my-config.json
```

Report progress as each stage completes. The output is `./channel-mroi.html`
(override with `output_path` in the config): a single self-contained file that
opens in any browser with no server. The user can share it by email or Slack
attachment, or upload it to their own static hosting; recipients need nothing
installed. To refresh with a new API pull: add `--rebuild`.

## Reference

- `<skill_dir>/references/api-reference.md`: the Recast API endpoints the script uses and their error codes.
- `<skill_dir>/references/customize.md`: branding, data shape and scheduling options. Edits to the script or template must be made on a copy outside `<skill_dir>`, since the plugin folder is replaced on update.
- If API behavior is unclear, consult the official docs before changing endpoint paths, authentication, polling or response parsing: https://docs.getrecast.com/docs/the-recast-api, https://docs.getrecast.com/docs/the-insights-api, https://docs.getrecast.com/docs/api-faq and https://app.getrecast.com/api-docs/index.html.

## Troubleshooting

| Symptom | Likely cause | Response |
|---|---|---|
| `RECAST_PAT is not set` | Neither the environment nor `./.env` has the token | Tell the user to set `RECAST_PAT` in their environment or in `.env` in the folder they run from (no quotes). Never ask for the token in chat. |
| `RECAST_PAT still contains a placeholder` | `.env` still holds the example value | Ask the user to replace it with their real token. |
| `401 Unauthorized` | Token rejected | Ask them to regenerate it in the Recast app and update their environment or `.env`. The old token is invalid. |
| `KPI '...' not found` | Name does not match the model | Echo the available KPIs from the error message and ask them to confirm the exact, case-sensitive spelling. |
| `KPI '...' has no depvars` | No active deployment for that KPI | Ask the user to confirm the model is active in the Recast app. |
| 422 `is not a supported report_type` | Report type never run for this client | See First-time setup: run an Insights Overview report once in the Recast UI, then re-run. |
| `Report polling timed out` | Recast queue dropped the job | Re-run the build; the backend occasionally drops queued jobs. |
| Output HTML opens blank | Corrupted cached CSV | Delete `./data/` and re-run with `--rebuild`. |
| `recast_runner.py` or `template.html` missing | Incomplete plugin install | Tell the user to reinstall or update the Recast plugin. |

## What this skill does NOT do

- Modify any file in `<skill_dir>`
- Write anything except `./data/` (cached CSVs) and the output HTML in the current working folder
- Read, print or edit `.env`, or handle the token

Stay scoped to running the build.
