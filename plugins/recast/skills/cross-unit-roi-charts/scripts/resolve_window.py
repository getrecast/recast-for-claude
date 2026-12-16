#!/usr/bin/env python3
"""
Resolve the reporting window for two Recast deployments.

Rules
  1. Valid range = OVERLAP of the two deployments' [start_date, end_date] (from get_deployment).
     No overlap -> exit 1 (charts can't be built).
  2. No dates requested -> use the full overlap.
  3. Requested dates are clipped to the overlap (reported as a note).
  4. Minimum window = --min-days (default 30). If the (clipped) window is shorter, extend it
     BACKWARD from its end date (then forward if it hits the overlap start) to reach the minimum.
     --allow-short skips this - use it only when the user explicitly asked for a shorter window.
  5. If the overlap itself is shorter than the minimum, use the full overlap and warn.

Prints JSON: {"start_date", "end_date", "days", "overlap": {...}, "notes": [...]}
"""
import argparse
import json
import sys
from datetime import date, timedelta


def d(s):
    return date.fromisoformat(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a-start", required=True)
    ap.add_argument("--a-end", required=True)
    ap.add_argument("--b-start", required=True)
    ap.add_argument("--b-end", required=True)
    ap.add_argument("--start", help="user-requested start (YYYY-MM-DD)")
    ap.add_argument("--end", help="user-requested end (YYYY-MM-DD)")
    ap.add_argument("--min-days", type=int, default=30)
    ap.add_argument("--allow-short", action="store_true",
                    help="user explicitly asked for a window shorter than --min-days")
    a = ap.parse_args()

    o_start = max(d(a.a_start), d(a.b_start))
    o_end = min(d(a.a_end), d(a.b_end))
    notes = []
    if o_start > o_end:
        print(json.dumps({"error": f"No overlap: A {a.a_start}..{a.a_end}, B {a.b_start}..{a.b_end}"}))
        sys.exit(1)
    o_days = (o_end - o_start).days + 1

    start = d(a.start) if a.start else o_start
    end = d(a.end) if a.end else o_end
    if start > end:
        start, end = end, start
        notes.append("Requested start was after end; swapped.")
    if start < o_start or end > o_end:
        notes.append(f"Requested window clipped to overlap {o_start}..{o_end}.")
        start, end = max(start, o_start), min(end, o_end)
        if start > end:  # requested window entirely outside overlap -> latest min-days of overlap
            end = o_end
            start = max(o_start, end - timedelta(days=a.min_days - 1))
            notes.append("Requested window was outside the overlap; using the most recent part of the overlap.")

    days = (end - start).days + 1
    if days < a.min_days and not a.allow_short:
        if o_days < a.min_days:
            start, end = o_start, o_end
            notes.append(f"Overlap is only {o_days} days (< {a.min_days}); using the full overlap.")
        else:
            need = a.min_days - days
            back = min(need, (start - o_start).days)
            start -= timedelta(days=back)
            end += timedelta(days=need - back)
            notes.append(f"Window extended from {days} to {a.min_days} days (minimum). "
                         f"Re-run with --allow-short only if the user explicitly wants the shorter window.")
    elif days < a.min_days:
        notes.append(f"Short window ({days} days) kept at user request - ROI intervals will be wide.")

    print(json.dumps({
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "days": (end - start).days + 1,
        "overlap": {"start_date": o_start.isoformat(), "end_date": o_end.isoformat(), "days": o_days},
        "notes": notes,
    }, indent=2))


if __name__ == "__main__":
    main()
