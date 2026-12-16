---
name: cross-unit-roi-charts
description: >-
  Compare channel ROI across two Recast business-unit or revenue dashboards using
  the Recast MCP. Build a combined-ROI stacked chart and a spend-sized positioning
  chart, with HTML, SVG and CSV outputs. Use for two-unit channel comparisons;
  supports ROI models only, not CPA models or model-refresh comparisons.
---

# Cross-unit ROI comparison

Show which channels have higher modeled returns across two units, which lean
toward one unit, and what their combined return is when the outcomes can be added.
Pull data through the connected Recast MCP; use the bundled Python helpers for
repeatable calculations and chart layout. The user does not need an API key or
to run code themselves. The agent needs a Python 3 execution environment.

## Data and privacy

- This reusable skill contains no account data, credentials or preselected
  deployments. Authenticate through the user's existing Recast MCP connection.
  Never ask them to paste a token into this skill or an output file.
- For a demo, public example or library submission, use newly invented data only.
  Do not retrieve client data, rename a real account, or reuse its numbers.
  Pass `--illustrative`; label all numbers and ranges as illustrative, not model
  results. The public library example is not a source of model estimates.
- For a user's private analysis, use only the account and dashboards they request.
  Keep downloaded reports in a temporary working directory. Do not include raw
  reports, client identifiers or credentials in a reusable skill or public page.

## Workflow

1. **Resolve the two units.** Use `list_clients`, then `list_deployments` and
   `get_deployment` through the connected MCP. Match the requested account rather
   than inventing a slug. Select the requested dashboards' active deployments
   (newest model date if several); state both model dates. Resolve ambiguous
   account/dashboard names with the user. Preserve their unit order: A is the
   first stack segment and x-axis, B the second segment and y-axis.

2. **Check that combining is valid.** Both must be `model_type == "roi"`, in the
   same currency and compatible outcome units, using the same definition of
   channel spend over the same dates. Outcomes must be additive and must not
   count the same revenue twice. For example, distinct Retail and Online revenue
   can be added; current revenue plus LTV containing that revenue cannot. Matching
   currency symbols or similarly named channels alone do not establish this.
   Verify from deployment metadata and the analyst's knowledge; ask if unknown.
   Stop the combined analysis for CPA, incompatible KPIs or separate spend pools.
   Offer a separately specified side-by-side analysis instead of adding ratios.

3. **Resolve one shared window.** Run the bundled helper with each deployment's
   actual data start/end dates, and requested dates if any:

   ```bash
   python3 <skill_dir>/scripts/resolve_window.py \
     --a-start <A_START> --a-end <A_END> \
     --b-start <B_START> --b-end <B_END> \
     --start <REQUESTED_START> --end <REQUESTED_END>
   ```

   Omit the requested dates for the full overlap. It clips dates to the overlap
   and extends short windows to 30 days where possible. Use `--allow-short` only
   when the user explicitly wants the shorter period. No overlap means stop.
   State the resolved dates and all adjustment notes; use these exact dates for
   both units and any aggregate.

4. **Check for the corresponding aggregate.** Look for an active aggregate of
   exactly these two current component deployments, with the same outcome basis,
   currency, spend and window. Verify the component identities from metadata or
   analyst confirmation; names and similar totals are not proof. If there are
   several qualifying aggregates, ask which to use. If none can be verified,
   continue without a combined interval. Never manufacture a joint interval by
   adding separate quantiles or assuming independence.

5. **Pull channel ROI and spend.** Discover the connected server's tool signatures.
   Run `compute_insights_overview` for each deployment using the same resolved
   dates, directly or through `run_tool` as exposed by the server. Start the
   requests before waiting. Poll the report to success with the server's report
   polling tool, then use `download_report` for `summaries-total-roi`. Use
   `summaries-direct-roi` only if direct ROI was requested, for every unit and the
   aggregate alike. Required CSV columns are `channel`, `mean`, `2.5%`, `25%`,
   `50%`, `75%`, `97.5%`, `spend`. Save the CSVs unchanged in a temporary work
   directory. Do not confuse the `overall` row with a channel.

6. **Render with the bundled helper.**

   ```bash
   python3 <skill_dir>/scripts/build_charts.py \
     --csv-a <WORK_DIR>/unit_a.csv --name-a "Retail" --short-a "Retail" \
     --csv-b <WORK_DIR>/unit_b.csv --name-b "Online" --short-b "Online" \
     --currency '$' --basis total --window "<START> to <END>" \
     --title "Cross-unit ROI comparison" --out-dir <OUTPUT_DIR>
   ```

   Replace the generic labels with the requested unit names for private analyses.
   If verified, add `--csv-combined <WORK_DIR>/aggregate.csv --combined-name
   "Combined units"`. The renderer checks shared spend and aggregate means/spend
   again; numerical agreement is a safeguard, not aggregate-provenance proof.
   Use `--ci 95` if requested; default is a 50% credible interval (25th–75th
   posterior percentiles), only where a verified aggregate supplies it.

   Use `--dense` for more than 10 channels; it numbers bubbles, adds a full key,
   and pins high outliers at the axis edge with their true values labeled.
   `--acronyms ctv,dtc` preserves additional acronyms in channel labels.

7. **Inspect and deliver.** Open/screenshot the HTML, check labels and ranges,
   and present the HTML, both SVGs and merged CSV. Relay every warning, including
   skipped or unmatched channels and unavailable combined intervals. On any
   `STOP:` error, explain the failed condition; do not weaken validation to force
   a combined chart. Keep data limitations visible in the report itself.

## How to interpret the output

- Combined ROI is `ROI_A + ROI_B` only for compatible, non-overlapping outcomes
  earned on the same dollars. Spend is counted once, not added across units.
- Prefer the verified aggregate's joint posterior interval. If an aggregate's
  point estimate or spend does not match a channel, that channel's combined
  interval is omitted and visibly reported. Separate marginal quantiles are
  insufficient to recover a combined credible interval.
- The positioning chart uses each unit's posterior mean and unweighted median
  channel ROI. **Win-win** means at or above the median on both axes; **A lean**
  and **B lean** mean above one median and below the other; **below median** means
  below both. These are relative positions, not profitability tests, evidence
  that effects differ statistically, or recommendations to change budgets.
- Bubbles indicate one shared spend amount. Normal-mode bubble area is
  proportional to spend. Dense mode uses a minimum radius for number legibility;
  its full key provides exact spend and ROI values.
- These are historical average ROIs, not marginal ROIs or a budget optimizer.
  Summarize the top combined point estimates and relative positions, retaining
  uncertainty. Do not infer causality beyond the model or write unsupported
  allocation recommendations.
- The layout requires at least two shared channels and nonnegative ROI point
  estimates. It rejects malformed/duplicate rows, non-finite numbers, negative
  spend and negative means. Zero-spend rows are reported and skipped. Unshared
  channels are reported as unknown on the missing unit, never treated as zero.
- State both model dates, the common window, currency, ROI basis and interval
  availability in the delivery. For illustrative outputs, say no model was run.

## Starter prompt

> Using the Recast MCP and the Cross-unit ROI Comparison skill, compare [UNIT A]
> and [UNIT B] for [ACCOUNT] over [DATE RANGE]. Verify that their revenue outcomes
> are additive and use the same spend. Build stacked combined ROI and a
> spend-sized positioning chart, using a verified aggregate for joint intervals
> if available. Otherwise omit combined intervals. Show relative channel
> positions and limitations, and deliver the HTML, SVGs and CSV.
