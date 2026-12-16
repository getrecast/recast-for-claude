---
name: experimentation-roadmap
description: >-
  Build the Experimentation Roadmap — a chart of each marketing channel's spend
  against how uncertain the model is about its ROI, so you can see where the
  next incrementality (lift) test is worth running. Use when someone asks "what
  should we test next?", "where is the model least sure?", or wants to prioritize
  geo/lift tests. Pulls live data through the Recast MCP; no code to run.
---

# Experimentation Roadmap

A lift test is worth running where two things are both true: you're spending real
money, and the model isn't sure what that money is doing. This report plots every
channel on those two axes — spend vs. ROI uncertainty — so the highest-value tests
fall out visually. It runs entirely through the Recast MCP reporting tools.

## When to use
- "What channel should we lift-test next?"
- "Where is the model least confident?"
- Planning a testing/experimentation roadmap for the quarter.

## How uncertainty is measured here
Recast is a Bayesian model, so every channel's ROI comes back as a full posterior,
not a point estimate. We use the **width of that ROI band as the uncertainty
signal**: a channel whose ROI could plausibly be 0.3x or 3.8x is one the data
hasn't pinned down, and a well-designed lift test would resolve it. (The dedicated
variance-decomposition report is not yet exposed over MCP; the ROI posterior band
is the available, and arguably clearer, uncertainty measure.)

## Workflow

1. **Resolve the client.** `list_clients` → use the only client, or match the one
   the user named. Never invent a slug.
2. **Pick the model.** `list_deployments` filtered by `dashboard_slug`; use the
   active / most recent deployment. Note `model_date`.
3. **Confirm the window.** Default to the trailing 90 days ending at `model_date`.
   Get the exact dates from `get_relative_date_ranges` (anchored at the
   deployment's `model_date`) and copy them verbatim; don't do date arithmetic.
   State the dates. Use `get_deployment` if you need more detail on the model.
4. **Pull ROI + spend.** `search_tools` to find the insights-overview builder,
   `run_tool` `compute_insights_overview` with the `deployment_id` and dates, then
   `wait_for_report`, which waits server-side until the report is done (do not
   poll `get_report`). `download_report` the **`summaries-total-roi`** CSV.
   Each row is a channel with `mean`, `2.5%`, `25%`, `50%`, `75%`, `97.5%`, and
   `spend`. (Drop the `overall` row.)
5. **Compute the two axes per channel:**
   - **Spend** = the `spend` column.
   - **ROI uncertainty** = the posterior band width. Use relative width
     `(97.5% − 2.5%) / mean` so channels on different ROI scales compare fairly.
     (Absolute width `97.5% − 2.5%` is fine if you'd rather keep ROI units.)
   - **Test-priority score** = `spend × relative_width` — dollars at stake ×
     how unsure the model is. This ranks the roadmap.
6. **Plot it.** Scatter with spend on the x-axis and ROI uncertainty on the
   y-axis, one labeled dot per channel. Shade the high-spend / high-uncertainty
   region as the "test next" zone. Size or color dots by test-priority score.
7. **Write the read.** Rank the top 2–3 test candidates by priority score, and —
   just as important — call out the trap: a very-high-spend channel with a tight
   band is one the model already understands, so a test there mostly confirms
   rather than teaches.

## Output rules
- Lead with the ranked "test next" list, not the chart. The chart supports it.
- Always name the channel the model is already confident about, so nobody wastes
  a test on it. High spend alone is not a reason to test.
- Show the actual ROI band for each recommended channel (e.g. "non-branded
  search: 1.4x, but the band runs 0.3x–3.8x").
- Note this ranks *where a test has the most value*, not that any channel is
  good or bad — a wide band is a knowledge gap, not a verdict.
- Source stamp: model date, window, "via Recast MCP."

## Starter prompt (paste into any Claude connected to the Recast MCP)
> Using the Recast MCP, build me an Experimentation Roadmap for [CLIENT], KPI
> [DASHBOARD]. Pull the trailing 90 days from the latest model's insights
> overview total-ROI table. For each channel compute spend and ROI-band width
> (97.5% − 2.5%, relative to the mean), rank channels by spend × relative width,
> and plot spend vs. ROI uncertainty highlighting the "test next" quadrant. Tell
> me the top 3 lift-test candidates and which high-spend channel the model is
> already confident about.
