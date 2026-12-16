---
name: lower-funnel-decomposition
description: >-
  Build the Lower-Funnel Decomposition — trace where a lower-funnel channel's
  demand actually comes from, splitting its modeled effect into the organic
  baseline plus each upper-funnel channel that drove it. Use when someone asks
  "what's really driving my branded search / retargeting?", "is this channel
  organic or bought?", or wants to avoid double-counting lower-funnel channels.
  Pulls live data through the Recast MCP; no code to run. Not for single ad-hoc
  ROI questions (the Recast MCP answers those directly) or for pulling report
  data as CSV through the API (use reporter-api).
---

# Lower-Funnel Decomposition

Lower-funnel channels — branded search, retargeting — look cheap and efficient,
but a lot of what they "convert" is demand created upstream by TV, prospecting,
and the brand itself. This report traces a lower-funnel channel's modeled effect
back to its sources: how much is organic baseline, and how much each upper-funnel
channel drove into it. It runs entirely through the Recast MCP.

## When to use
- "Where does my branded search demand actually come from?"
- "Is retargeting incremental, or is it capturing demand I already paid for?"
- Any time you need to keep a lower-funnel channel from stealing upstream credit.

## Workflow

1. **Resolve the client.** `list_clients` → the only client, or the named one.
2. **Pick the model.** `list_deployments` by `dashboard_slug`; active / most
   recent deployment. Note `model_date`.
3. **Confirm the window.** Default trailing 90 days ending at `model_date`. Get
   the dates from `get_relative_date_ranges` (anchored at `model_date`) and copy
   them verbatim; don't do date arithmetic. Use `get_deployment` if you need
   more detail on the model.
4. **Pull the decomposition.** `search_tools` to find the builder, `run_tool`
   `compute_lower_funnel_waterfall` with the `deployment_id` and dates, then
   `wait_for_report`, which waits server-side until the report is done (do not
   poll `get_report`). If you need several reports, start all of them first,
   then wait on all of them. The report returns one summary CSV **per
   lower-funnel channel** (key `channel_summaries-{channel}-summary_table`) plus
   a daily effects table. `download_report` the summary CSV for the channel(s)
   you care about.
5. **Read each summary CSV.** One row per driver:
   - `intercept` = organic / baseline demand (not driven by any paid channel).
   - each upper-funnel `channel` = spend and effect it drove into this
     lower-funnel channel, with `spend_driven`, `driving_rate_*`, and
     `effect_driven_mean/median/p25/p75`.
   - `spikes`, `Unexplained Variation` = round out the total; usually small.
6. **Rank the drivers** by `effect_driven_mean`. Separate organic (intercept)
   from paid drivers so the story is clear.
7. **Plot it.** A horizontal bar or waterfall of `effect_driven` by source:
   baseline/organic first, then each upper-funnel channel, largest to smallest.
8. **Write the read.** State what share is organic vs. paid, then name the
   dominant paid engine. The headline is usually "most of this is organic, and
   of the paid share, [channel] is doing the heavy lifting" — which tells you
   what to protect and what not to over-credit.

## Output rules
- Always split **organic (intercept) vs. paid** first — it's the whole point.
  A lower-funnel channel that's mostly organic should not be scaled as if spend
  drives it.
- Name the single biggest **paid** driver explicitly; that's the upstream engine
  you'd actually be cutting if you cut this "efficient" lower-funnel line.
- Report effect in the model's KPI units, with ranges where they matter
  (`effect_driven_p25`–`p75`).
- If the model has only one lower-funnel channel, that's fine — run it for that
  one. If it has several, produce one panel each and note which is most
  upstream-dependent.
- Source stamp: model date, window, "via Recast MCP."

## Starter prompt (paste into any Claude connected to the Recast MCP)
> Using the Recast MCP, build me a Lower-Funnel Decomposition for [CLIENT], KPI
> [DASHBOARD]. Pull the trailing 90 days from the latest model's lower-funnel
> waterfall. For each lower-funnel channel, split its modeled effect into organic
> baseline vs. each upper-funnel channel that drove it, rank the drivers, and plot
> a waterfall. Tell me what share is organic and which paid channel is the biggest
> upstream engine.
