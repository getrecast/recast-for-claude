---
name: deployment-comparison
description: >-
  Build the Deployment Comparison — a deck putting two Recast model deployments
  side by side on channel ROI/CPA, KPI contribution, and the marketing-vs-baseline
  split, across trailing 30/90/365-day windows anchored to the same end date. Use
  when someone asks "what changed between these two models?", "did the refresh
  move anything?", "we reran with new priors, show me the impact", or wants a
  model experiment readout for a client. The skill pulls the charts and the
  numbers and stops there: it makes no inferences and writes no takeaways. It
  prompts the analyst for the narrative and renders their words verbatim. Pulls
  live data through the Recast MCP; no code to run. Not for single ad-hoc ROI
  questions (the Recast MCP answers those directly) or for pulling report data
  as CSV through the API (use reporter-api).
---

# Deployment Comparison

Every re-fit moves the numbers a little. The question is whether any of it means
anything. This report compares two deployments of the same model channel by
channel, and ranks each channel by how far its estimate moved **relative to how
much the models claim to know** — so ordinary re-estimation noise stops looking
like a finding. It replaces the hand-built experiment-readout deck, and it runs
entirely through the Recast MCP reporting tools.

## Division of labour — read this first

**You build the evidence. The analyst writes the meaning.** This is the point of
the report, not a stylistic preference: a deck that presents model output as
conclusions is exactly what this replaces.

You **do**: pull the reports, compute the comparison, draw the charts, and state
the mechanical facts — what moved, by how much, in which direction, over what
window, at what share of spend.

You **do not**: explain *why* something moved, attribute it to a config change,
call a channel good or bad, judge whether a shift matters, write the takeaways,
write the recommendation, or decide what the experiment showed. If you catch
yourself writing a sentence containing "suggests", "indicates", "likely because"
or "this means", delete it and hand the observation to the analyst instead.

When the analyst gives you their narrative, **use their exact words**. Do not
rewrite, tighten, expand, re-order, add adjectives, or make it flow better.
Placeholders stay visibly empty until they fill them.

## When to use
- "We changed the priors / added a channel / re-fit on new data — did it matter?"
- "What's different between deployment X and deployment Y?"
- Presenting a model experiment or a weekly refresh to a client.

## How movement is measured here
Recast returns a full posterior per channel, so the comparison is between two
distributions, not two numbers. The ranking metric is the **standardised shift**:

```
shift = (mean_B − mean_A) / mean(IQR width)        IQR = 75% − 25%
```

The numerator is the movement; the denominator is how much the two models claim
to know. A shift of 1.0 means the estimate moved by a full interval width. It is
scale-free, so a 40x channel and a 4x channel rank on the same axis. Flag at
**|shift| ≥ 0.25** by default.

Percentage change is the wrong ranking here: a channel that moves 13% inside a
band three times that wide has not really moved, and one that moves 5% on a tight
band has. Requiring the two interquartile ranges to fully separate is also the
wrong bar — on two fits of the same model it essentially never happens, so report
it as a secondary badge and never as the gate.

## Workflow

1. **Resolve the client.** `list_clients` → use the only client, or match the one
   the user named. Never invent a slug.
2. **Get both deployments.** `list_deployments` filtered by `dashboard_slug`.
   `get_deployment` on each: record `model_type`, `end_date`, `currency_symbol`.
   `model_type` drives everything — `"cpa"` means lower is better, `"roi"` means
   higher is better and the metric prints as a multiple (`8.79×`), not a currency
   amount. Different `dashboard_slug` values are different KPIs and different
   `model_type` values are reciprocal metrics: in both cases stop and ask.
3. **Ask what to call each model.** Default to *Current Model* and *Experimental
   Model*, and ask for a one-line subtitle for each ("in production", "equal
   priors, rerun 2026-09-05"). Do not infer either from `active`, `created_at` or
   anything else in the deployment record — a mislabelled arm is worse than an
   unlabelled one.
4. **Anchor both on the earlier end date.** `get_relative_date_ranges` anchors on
   whichever deployment you ask about, so call it per deployment, then take
   `anchor = min(A.end_date, B.end_date)` and derive the windows yourself:
   30d = `anchor − 29 → anchor`, 90d = `anchor − 89`, 365d = `anchor − 364`.
   Reusing one model's trailing windows for both compares different calendar
   weeks and charges the difference to the model change. State the anchor.
5. **Pull six reports, then wait on all six.** `compute_insights_overview` for
   each deployment × each window. Fire all six before waiting on any — they take
   a couple of minutes each and waiting serially triples the runtime. From each,
   `download_report` two CSVs: **`summaries-total-roi`** (channel ROI/CPA with
   quantiles, plus an `overall` row) and **`summaries-direct-impact_unshifted`**
   (contribution, including `intercept` and `spikes`). Total ROI credits a
   channel for what it drove downstream; direct impact rows sum without
   double-counting; unshifted dates impact to the spend rather than the
   conversion, which is the cleaner like-for-like over a fixed window. Label
   whichever basis you used on the slide. The `highlights` block carries baseline
   vs paid with p25/p75 — no extra download needed.
6. **Check they are actually different models.** Byte-identical CSVs mean the two
   IDs point at the same underlying fit, usually an internal staging twin. Say so
   and ask for a different pair rather than rendering a deck of zeros.
7. **Build the deck** as an interactive HTML artifact: a window selector
   (30/90/365), a live threshold slider, and one slide each for the account-level
   metric, marketing vs baseline, channel ROI/CPA as a two-row dumbbell with IQR
   bars and 95% whiskers, the contribution waterfall, the contribution delta, and
   a sortable channel table. Add a contextual-variable slide only if the model has
   them (`compute_context_variable_summary`); drop the slide entirely if it does
   not. Open on a title slide and close on a recommendation slide. Every narrative
   slot renders as a visible empty prompt at this stage.
8. **Show the observations, then ask for the narrative.** Give the analyst a menu
   of raw observations to write from — never finished prose. The difference
   matters, because the analyst should be choosing what is worth saying rather
   than approving sentences you wrote:
   - Good: "search_non_branded moved 317 → 358 (+13%) but its IQR spans 215–762, so the shift is only +0.06"
   - Bad: "Search non-branded looks noisier in the experimental model, suggesting the prior change had limited effect"

   Then ask for these, and wait:

   | Slot | What it is |
   |---|---|
   | `experiment_title` | What to call this experiment |
   | `what_tested` | The hypothesis and the config change. **This is in no API — only the analyst has it.** |
   | `takeaways` | Up to three headline findings |
   | `recommendation` | Which model to adopt, or what is needed before that call |
   | `actions` | Next steps |

   Optional, and fine to skip: a takeaway per slide, plus "what changed", "was the
   direction expected", and "how much weight to put on it" for the read-out slide.

9. **Render their words verbatim, then stop.** Paste each answer in as written —
   no editing, no smoothing, no synthesis into a summary of your own. Unfilled
   optional slots disappear from the client-facing render; unfilled required ones
   stay visible as prompts, because a deck that quietly drops them looks finished
   when it is not.

## Output rules
- Never put a sentence in the deck the analyst did not write, other than the
  mechanical statements of what the numbers are.
- Lead with whether anything moved, not with the chart. "Nothing moved beyond its
  interval" is a result, and usually the right one.
- Weight every flag by spend share. A 0.4 shift on 1% of budget matters less than
  a 0.25 on 12%. Show spend share next to every flagged channel.
- Say plainly that this ranks channels and does not test them: it controls no
  error rate across the 8–25 channels compared, so with ~20 channels and a 0.25
  threshold a few flags are expected between two fits of the same model.
- The three windows are nested — 30d sits inside 365d — so a channel flagging in
  all three is one signal seen three times, not three confirmations. Footnote it.
- Report channels present in only one deployment separately. There is no shift to
  compute, and a new channel is often the point of the experiment.
- Source stamp: both deployment IDs, both model dates, the anchor, "via Recast MCP."

## Starter prompt (paste into any Claude connected to the Recast MCP)
> Using the Recast MCP, build me a Deployment Comparison for [CLIENT], KPI
> [DASHBOARD], between deployments [A] and [B]. Anchor both on the earlier model
> end date and pull the insights overview at 30, 90 and 365 days for each — fire
> all six before waiting. Use the total-ROI table for channel efficiency and the
> direct unshifted impact table for contribution. Rank channels by
> (mean_B − mean_A) ÷ mean IQR width, flag at 0.25, and build me an interactive
> deck with a window selector and a threshold slider. Ask me what to call each
> model. Do not interpret anything or write any takeaways — show me the
> observations, ask me for the narrative, and use my exact wording.
