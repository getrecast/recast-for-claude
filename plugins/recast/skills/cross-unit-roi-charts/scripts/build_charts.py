#!/usr/bin/env python3
"""
Render the two cross-unit ROI charts from a Recast "Channel Performance" style report:

  1. "Combined ROI, stacked and bracketed"  - horizontal stacked bars (unit A ROI + unit B ROI),
     sorted by combined ROI, with a bracket showing the combined credible interval
     (default 50% from a verified aggregate; omitted when unavailable).
  2. "Cross-unit positioning, at a glance"   - quadrant bubble chart, x = unit A ROI,
     y = unit B ROI, dashed dividers at the median across channels, bubble area ~ spend.

Inputs are two `summaries-*-roi` CSVs downloaded from Recast `compute_insights_overview`
reports (columns: channel, mean, 2.5%, 25%, 50%, 75%, 97.5%, spend), one per dashboard.

Outputs (in --out-dir):
  cross_unit_roi.html          standalone page with both sections (report styling)
  combined_roi_stacked.svg     chart 1 alone (CSS vars inlined)
  cross_unit_quadrant.svg      chart 2 alone (CSS vars inlined)
  cross_unit_roi_data.csv      the merged numbers behind both charts
"""
import argparse
import csv
import html
import math
import os
import re
import statistics
import sys

# --------------------------------------------------------------------------- style
PALETTE = {
    "--bg": "#F1ECE2", "--bg-card": "#FBF8F2", "--bg-subtle": "#E5DDD0",
    "--ink": "#1A1814", "--ink-mid": "#4A453D", "--ink-mute": "#8A8275", "--rule": "#D6CDBE",
    "--unit-a": "#C04B1A", "--unit-a-soft": "rgba(192, 75, 26, 0.12)",
    "--unit-b": "#1E4A52", "--unit-b-soft": "rgba(30, 74, 82, 0.12)",
    "--gold": "#B8841F", "--danger": "#8B2914",
}

SVG_CLASS_CSS = """
.bar-label{font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:12px;font-weight:500;fill:#1A1814}
.bar-value{font-family:'IBM Plex Mono',ui-monospace,monospace;font-size:11px;fill:#4A453D}
.bar-spend{font-family:'IBM Plex Mono',ui-monospace,monospace;font-size:10px;fill:#8A8275}
.axis-label{font-family:'IBM Plex Mono',ui-monospace,monospace;font-size:10px;fill:#8A8275;letter-spacing:0.05em}
.grid-line{stroke:#D6CDBE;stroke-width:1}
.axis-line{stroke:#4A453D;stroke-width:1}
"""

ACRONYMS = {"tv", "ctv", "ott", "ooh", "dooh", "seo", "sem", "sms", "ppc", "cpc", "dtc",
            "b2b", "ai", "yt", "pr", "uk", "us", "eu", "dm", "rtb", "dsp", "vod", "ltv", "cpa", "cta"}  # extend per run with --acronyms
BRANDS = {"tiktok": "TikTok", "youtube": "YouTube", "linkedin": "LinkedIn",
          "pmax": "PMax", "applovin": "AppLovin"}


def pretty_channel(slug: str) -> str:
    out = []
    for w in slug.replace("-", "_").split("_"):
        lw = w.lower()
        if lw in ACRONYMS:
            out.append(lw.upper())
        elif lw in BRANDS:
            out.append(BRANDS[lw])
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


def fmt_money(v: float, sym: str) -> str:
    if abs(v) >= 1e9:
        return f"{sym}{v/1e9:.2f}B"
    if abs(v) >= 1e6:
        return f"{sym}{v/1e6:.2f}M"
    if abs(v) >= 1e3:
        return f"{sym}{v/1e3:.0f}K"
    return f"{sym}{v:,.0f}"


def x_(v: float) -> str:
    return f"{v:.2f}\u00d7"


def nice_step(max_val: float, target_ticks: int = 7) -> float:
    raw = max_val / max(target_ticks, 1)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def axis_max(v: float, target_ticks: int):
    step = nice_step(v, target_ticks)
    return step * math.ceil(v / step - 1e-9), step


def tick_label(v: float) -> str:
    return (f"{v:g}" if abs(v - round(v)) > 1e-9 else f"{int(round(v))}") + "&times;"


# --------------------------------------------------------------------------- data
SKIPPED = []
SKIPPED_CH = set()   # channel slugs dropped for no spend / NaN ROI (any file)
EXCLUDED = {"a": [], "b": []}   # channels present in only one model (not plotted)
CI_COLS = {50: ("25%", "75%"), 95: ("2.5%", "97.5%")}
CI = 50  # set from --ci in main()
JOINT_NAME = ""
MIXED_CI = False
ILLUSTRATIVE = False


def read_roi_csv(path):
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"channel", "mean", "spend", *CI_COLS[CI]}
        if not required.issubset(reader.fieldnames or []):
            sys.exit("STOP: ROI CSV is missing required columns.")
        seen = set()
        for r in reader:
            ch = (r.get("channel") or "").strip()
            if not ch or ch in seen:
                sys.exit("STOP: Empty or duplicate channel in ROI CSV.")
            seen.add(ch)
            if ch.lower() in ("overall", "intercept", "spikes", "baseline") or ch.lower().startswith("spike"):
                continue
            try:
                mean, spend = float(r["mean"]), float(r["spend"])
                lo, hi = (float(r[c]) for c in CI_COLS[CI])
            except (ValueError, TypeError):
                sys.exit("STOP: ROI CSV contains an invalid numeric value.")
            if not all(math.isfinite(v) for v in (mean, spend, lo, hi)):
                sys.exit("STOP: ROI CSV contains a non-finite numeric value.")
            if spend < 0 or mean < 0 or lo > hi:
                sys.exit("STOP: This layout requires nonnegative spend and ROI means, and ordered interval bounds.")
            if spend == 0:
                SKIPPED.append(f"{ch} ({os.path.basename(path)}): no spend in window")
                SKIPPED_CH.add(ch)
                continue
            rows[ch] = {"mean": mean, "lo": lo, "hi": hi, "spend": spend}
    return rows


def merge(a, b, joint=None, joint_tol=0.05, names=("unit A", "unit B"), spend_tol=0.001):
    warnings = [f"Skipped {x}" for x in SKIPPED]
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    EXCLUDED["a"], EXCLUDED["b"] = only_a, only_b
    if only_a:
        warnings.append(f"Excluded ({names[0]} only; unknown on {names[1]}): " + ", ".join(only_a))
    if only_b:
        warnings.append(f"Excluded ({names[1]} only; unknown on {names[0]}): " + ", ".join(only_b))
    merged = []
    for ch in sorted(set(a) & set(b)):
        ra, rb = a[ch], b[ch]
        gap = abs(ra["spend"] - rb["spend"]) / max(ra["spend"], rb["spend"])
        if gap > spend_tol:
            sys.exit(f"STOP: Shared spend differs for {ch}. Combined ROI requires the same dollars on both units.")
        m = {"channel": ch, "name": pretty_channel(ch), "spend": ra["spend"],
             "a": ra["mean"], "a_lo": ra["lo"], "a_hi": ra["hi"],
             "b": rb["mean"], "b_lo": rb["lo"], "b_hi": rb["hi"],
             "comb": ra["mean"] + rb["mean"], "comb_lo": None, "comb_hi": None}
        j = joint.get(ch) if joint is not None else None
        if j is not None:
            mean_gap = abs(j["mean"] - m["comb"]) / max(abs(m["comb"]), 1e-9)
            spend_gap = abs(j["spend"] - m["spend"]) / max(j["spend"], m["spend"])
            if mean_gap <= joint_tol and spend_gap <= spend_tol:
                m["comb_lo"], m["comb_hi"], m["joint"] = j["lo"], j["hi"], True
        if joint is not None and not m.get("joint"):
            warnings.append(f"Combined interval unavailable for {m['name']}: aggregate is missing or its mean/spend does not match.")
        merged.append(m)
    if joint is None:
        warnings.append("Combined intervals unavailable: no verified aggregate supplied. Separate unit quantiles were not added.")
    merged.sort(key=lambda m: m["comb"], reverse=True)
    return merged, warnings


# --------------------------------------------------------------------------- chart 1
def stacked_svg(data, A, B, sym):
    X0, X1 = 220.0, 830.0          # plot area; right side reserved for value + spend labels
    ROW, BAR_H, TOP = 50, 22, 30
    n = len(data)
    plot_bottom = TOP + n * ROW - 8
    H = plot_bottom + 50
    vmax = max(1.0, max(max(m["comb_hi"] or m["comb"], m["comb"]) for m in data))
    amax, step = axis_max(vmax, 7)
    amin = min(0.0, min(m["comb_lo"] or 0 for m in data))
    sx = (X1 - X0) / (amax - amin)

    def X(v):
        return X0 + (v - amin) * sx

    p = [f'<svg viewBox="0 0 1080 {H}" xmlns="http://www.w3.org/2000/svg" role="img" '
         f'aria-label="Combined {html.escape(A["name"])} and {html.escape(B["name"])} ROI by channel with bracketed confidence intervals">']
    p.append("<g>")
    t = 0.0
    ticks = []
    while t <= amax + 1e-9:
        ticks.append(t)
        t += step
    for t in ticks:
        p.append(f'<line class="grid-line" x1="{X(t):.1f}" y1="20" x2="{X(t):.1f}" y2="{plot_bottom}"/>')
    p.append("</g><g>")
    for t in ticks:
        p.append(f'<text x="{X(t):.1f}" y="{plot_bottom+20}" class="axis-label" text-anchor="middle">{tick_label(t)}</text>')
    p.append(f'<text x="{(X0+X1)/2:.0f}" y="{plot_bottom+42}" class="axis-label" text-anchor="middle" '
             f'style="letter-spacing:0.12em;">COMBINED RETURN ON AD SPEND &rarr;</text></g>')

    for i, m in enumerate(data):
        y = TOP + i * ROW
        cy = y + BAR_H / 2
        wa = max(m["a"], 0) * sx
        wb = max(m["b"], 0) * sx
        p.append("<g>")
        dag = "\u2020" if (MIXED_CI and not m.get("joint")) else ""
        p.append(f'<text x="{X0-10:.0f}" y="{y+14}" class="bar-label" text-anchor="end">{html.escape(m["name"])}{dag}</text>')
        p.append(f'<rect x="{X(0):.1f}" y="{y}" width="{wa:.1f}" height="{BAR_H}" fill="var(--unit-a)" opacity="0.85" rx="1"/>')
        p.append(f'<rect x="{X(0)+wa:.1f}" y="{y}" width="{wb:.1f}" height="{BAR_H}" fill="var(--unit-b)" opacity="0.85"/>')
        lo, hi = (X(m["comb_lo"]), X(m["comb_hi"])) if m.get("joint") else (X(m["comb"]), X(m["comb"]))
        # inline segment values only where they fit and don't sit under the CI bracket
        for val, cx, wseg in ((m["a"], X(0) + wa / 2, wa), (m["b"], X(0) + wa + wb / 2, wb)):
            if wseg >= 36 and (cx + 17 < lo or cx - 17 > hi):
                p.append(f'<text x="{cx:.0f}" y="{y+15}" text-anchor="middle" class="bar-value" style="font-size:10px; fill:#fff;">{x_(val)}</text>')
        if m.get("joint"):
            p.append(f'<line x1="{lo:.1f}" y1="{cy:.0f}" x2="{hi:.1f}" y2="{cy:.0f}" stroke="var(--ink)" stroke-width="1.5"/>')
            for xx in (lo, hi):
                p.append(f'<line x1="{xx:.1f}" y1="{cy-6:.0f}" x2="{xx:.1f}" y2="{cy+6:.0f}" stroke="var(--ink)" stroke-width="1.5"/>')
        lx = max(hi, X(0) + wa + wb) + 16
        p.append(f'<text x="{lx:.0f}" y="{y+14}" class="bar-value" style="font-weight:600;">{x_(m["comb"])}</text>')
        ci_text = (("Illustrative range" if ILLUSTRATIVE else f"{CI}% CI") + f': {m["comb_lo"]:.2f}–{m["comb_hi"]:.2f}×') if m.get("joint") else "Joint interval unavailable"
        p.append(f'<text x="{lx:.0f}" y="{y+27}" class="bar-value" style="font-size:10px;">{ci_text}</text>')
        p.append(f'<text x="{lx:.0f}" y="{y+40}" class="bar-spend">{fmt_money(m["spend"], sym)} &middot; '
                 f'{x_(m["a"])} {html.escape(A["short"])} + {x_(m["b"])} {html.escape(B["short"])}</text>')
        p.append("</g>")
    p.append("</svg>")
    return "\n".join(p)


# --------------------------------------------------------------------------- chart 2
QUADS = {
    "win":  {"label": "WIN-WIN", "color": "var(--gold)", "fill": "rgba(184, 132, 31, 0.05)", "cls": "win"},
    "b":    {"color": "var(--unit-b)", "fill": "rgba(30, 74, 82, 0.04)", "cls": "unitb"},
    "a":    {"color": "var(--unit-a)", "fill": "rgba(192, 75, 26, 0.04)", "cls": "unita"},
    "weak": {"label": "BELOW MEDIAN", "color": "var(--danger)", "fill": "rgba(139, 41, 20, 0.04)", "cls": "weak"},
}
QUAD_ORDER = ["win", "a", "b", "weak"]
COMPACT_ABOVE = 10  # >10 channels -> quadrant labels show name only
LABEL_TOP_SPEND = 0  # N>0: label only the N biggest-spend channels (plus clipped outliers)
LEADER_ALL = False   # True: every named label gets a leader line (labels start a visible distance from the dot)
ANGLE45 = False      # True: labels prefer a 45-degree offset: NW for dots below the plot diagonal, SE for dots above it
NUMBER_INSIDE = False  # True: numbers sit centered in their dots (min dot radius raised so they fit); nudged only to clear overlaps
NUMBER_REST = False  # True: unlabeled dots get a number, with a key under the plot
LABEL_EXTREMES = 0   # N>0: label only the top N and bottom N channels by combined ROI (plus clipped outliers)
CAP_OUTLIERS = False  # True: size each axis to the non-outlier points (Tukey fence); outliers pinned to the border


def quadrant(m, mx, my):
    hx, hy = m["a"] >= mx, m["b"] >= my
    return "win" if hx and hy else "a" if hx else "b" if hy else "weak"


def _rects_overlap(r1, r2):
    return max(0, min(r1[2], r2[2]) - max(r1[0], r2[0])) * max(0, min(r1[3], r2[3]) - max(r1[1], r2[1]))


def _circle_rect_overlap(cx, cy, r, rect):
    nx = min(max(cx, rect[0]), rect[2])
    ny = min(max(cy, rect[1]), rect[3])
    d = math.hypot(cx - nx, cy - ny)
    return max(0.0, r - d) * 20


def _segs_cross(a, b):
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) > (q[1] - p[1]) * (r[0] - p[0])
    p1, p2, p3, p4 = (a[0], a[1]), (a[2], a[3]), (b[0], b[1]), (b[2], b[3])
    return ccw(p1, p3, p4) != ccw(p2, p3, p4) and ccw(p1, p2, p3) != ccw(p1, p2, p4)


def quadrant_svg(data, A, B, sym):
    W, H = 640, 500
    PX0, PX1, PY0, PY1 = 70.0, 600.0, 30.0, 440.0
    def _fence_max(vals):
        if not CAP_OUTLIERS:
            return max(vals)
        q1, _, q3 = statistics.quantiles(vals, n=4)
        fence = q3 + 1.5 * (q3 - q1)
        return max(v for v in vals if v <= fence)

    xmax, xstep = axis_max(max(1.0, _fence_max([m["a"] for m in data]) * 1.05), 5)
    ymax, ystep = axis_max(max(1.0, _fence_max([m["b"] for m in data]) * 1.05), 5)
    medx = statistics.median(m["a"] for m in data)
    medy = statistics.median(m["b"] for m in data)

    def X(v):
        return PX0 + max(min(v, xmax), 0) / xmax * (PX1 - PX0)

    def Y(v):
        return PY1 - max(min(v, ymax), 0) / ymax * (PY1 - PY0)

    smax = max(m["spend"] for m in data) or 1
    mxp, myp = X(medx), Y(medy)
    qa_lbl = f'{A["name"].upper()} LEAN'
    qb_lbl = f'{B["name"].upper()} LEAN'

    p = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" role="img" '
         f'aria-label="Cross-unit quadrant: {html.escape(A["name"])} ROI vs {html.escape(B["name"])} ROI">']
    p.append(f'<rect x="{mxp:.1f}" y="{PY0}" width="{PX1-mxp:.1f}" height="{myp-PY0:.1f}" fill="{QUADS["win"]["fill"]}"/>')
    p.append(f'<rect x="{PX0}" y="{PY0}" width="{mxp-PX0:.1f}" height="{myp-PY0:.1f}" fill="{QUADS["b"]["fill"]}"/>')
    p.append(f'<rect x="{mxp:.1f}" y="{myp:.1f}" width="{PX1-mxp:.1f}" height="{PY1-myp:.1f}" fill="{QUADS["a"]["fill"]}"/>')
    p.append(f'<rect x="{PX0}" y="{myp:.1f}" width="{mxp-PX0:.1f}" height="{PY1-myp:.1f}" fill="{QUADS["weak"]["fill"]}"/>')
    p.append(f'<line x1="{mxp:.1f}" y1="{PY0}" x2="{mxp:.1f}" y2="{PY1}" stroke="var(--ink-mid)" stroke-width="0.5" stroke-dasharray="3,3" opacity="0.5"/>')
    p.append(f'<line x1="{PX0}" y1="{myp:.1f}" x2="{PX1}" y2="{myp:.1f}" stroke="var(--ink-mid)" stroke-width="0.5" stroke-dasharray="3,3" opacity="0.5"/>')

    # quadrant titles are drawn AFTER the bubbles (see end of function) so dots never cover them
    qtitles = [((mxp+PX1)/2, PY0+18, "var(--gold)", "WIN-WIN"),
               ((PX0+mxp)/2, PY0+18, "var(--unit-b)", html.escape(qb_lbl)),
               ((mxp+PX1)/2, PY1-10, "var(--unit-a)", html.escape(qa_lbl)),
               ((PX0+mxp)/2, PY1-10, "var(--danger)", "BELOW MEDIAN")]
    # quadrant corner labels count as occupied space for label placement
    occupied = [((mxp+PX1)/2-30, PY0+8, (mxp+PX1)/2+30, PY0+21), ((PX0+mxp)/2-50, PY0+8, (PX0+mxp)/2+50, PY0+21),
                ((mxp+PX1)/2-50, PY1-20, (mxp+PX1)/2+50, PY1-7), ((PX0+mxp)/2-50, PY1-20, (PX0+mxp)/2+50, PY1-7)]

    p.append(f'<line class="axis-line" x1="{PX0}" y1="{PY1}" x2="{PX1}" y2="{PY1}"/>')
    p.append(f'<line class="axis-line" x1="{PX0}" y1="{PY0}" x2="{PX0}" y2="{PY1}"/>')
    p.append('<g class="axis-label" text-anchor="middle">')
    t = 0.0
    while t <= xmax + 1e-9:
        p.append(f'<text x="{X(t):.0f}" y="{PY1+20:.0f}">{tick_label(t)}</text>')
        t += xstep
    p.append("</g>")
    p.append(f'<text x="{(PX0+PX1)/2:.0f}" y="{PY1+46:.0f}" class="axis-label" text-anchor="middle" style="letter-spacing:0.12em;">'
             f'{html.escape(A["name"].upper())} ROI &rarr;</text>')
    p.append('<g class="axis-label" text-anchor="end">')
    t = 0.0
    while t <= ymax + 1e-9:
        p.append(f'<text x="{PX0-8:.0f}" y="{Y(t)+4:.0f}">{tick_label(t)}</text>')
        t += ystep
    p.append("</g>")
    ymid = (PY0 + PY1) / 2
    p.append(f'<text x="22" y="{ymid:.0f}" class="axis-label" text-anchor="middle" transform="rotate(-90, 22, {ymid:.0f})" '
             f'style="letter-spacing:0.12em;">{html.escape(B["name"].upper())} ROI &rarr;</text>')

    # bubbles first (largest spend drawn first so small ones stay visible)
    R0, RS = (7.0, 9.9) if NUMBER_INSIDE else (0.0, 16.9)  # same max radius either way
    pts = []
    for m in data:
        q = quadrant(m, medx, medy)
        k = math.sqrt(m["spend"] / smax) if smax else 0
        pts.append({**m, "q": q, "cx": X(m["a"]), "cy": Y(m["b"]),
                    "r": R0 + RS * k, "halo": R0 + RS * k + 2.0})
    top_spend = max(pts, key=lambda d: d["spend"])["channel"]
    for d in pts:
        d["clip_x"], d["clip_y"] = d["a"] > xmax, d["b"] > ymax
        d["clipped"] = d["clip_x"] or d["clip_y"]
        d["disp"] = d["name"] + (f' ({x_(d["a"])} {A["short"]}, {x_(d["b"])} {B["short"]}) ' + ("\u2192" if d["clip_x"] else "\u2191")
                                   if d["clipped"] else "")
    if LABEL_TOP_SPEND > 0:
        by_spend = sorted(pts, key=lambda d: -d["spend"])
        cutoff = by_spend[min(LABEL_TOP_SPEND, len(by_spend)) - 1]["spend"]
        keep = {d["channel"] for d in pts if d["spend"] >= cutoff} | {d["channel"] for d in pts if d["clipped"]}
    elif LABEL_EXTREMES > 0:
        ranked = sorted(pts, key=lambda d: -(d["a"] + d["b"]))
        keep = {d["channel"] for d in ranked[:LABEL_EXTREMES] + ranked[-LABEL_EXTREMES:]} | {d["channel"] for d in pts if d["clipped"]}
    else:
        keep = {d["channel"] for d in pts}
    numbered = []
    if NUMBER_INSIDE:
        numbered = sorted(pts, key=lambda d: -d["spend"])
        for i, d in enumerate(numbered, 1):
            d["num"] = i
    elif NUMBER_REST:
        numbered = sorted([d for d in pts if d["channel"] not in keep], key=lambda d: -d["spend"])
        for i, d in enumerate(numbered, 1):
            d["num"], d["disp"] = i, str(i)
    bubbles, labels, leaders = [], [], []
    for d in sorted(pts, key=lambda d: -d["spend"]):
        c = QUADS[d["q"]]["color"]
        tip = f'{d["name"]}: {x_(d["a"])} {A["short"]} / {x_(d["b"])} {B["short"]}, spend {fmt_money(d["spend"], sym)}'
        ring = (f'<circle cx="{d["cx"]:.1f}" cy="{d["cy"]:.1f}" r="{d["halo"]+2:.1f}" fill="none" stroke="{c}" '
                f'stroke-width="1.2" stroke-dasharray="3,2"/>') if d["clipped"] else ""
        bubbles.append(f'<g><title>{html.escape(tip)}</title>'
                       f'<circle cx="{d["cx"]:.1f}" cy="{d["cy"]:.1f}" r="{d["halo"]:.1f}" fill="{c}" opacity="0.16"/>'
                       f'<circle cx="{d["cx"]:.1f}" cy="{d["cy"]:.1f}" r="{d["r"]:.1f}" fill="{c}"/>{ring}</g>')

    # greedy label placement: smallest-overlap candidate, placing bigger-spend channels first
    segs = []  # leader segments already drawn, so later labels steer around them
    named_ = [d for d in sorted(pts, key=lambda d: -d["spend"]) if d["channel"] in keep]
    label_order = [(d, False) for d in named_] + [(d, True) for d in numbered]
    for d, isnum in label_order:
        if isnum and NUMBER_INSIDE:
            fs = round(2 * min(o["r"] for o in pts) * 0.7, 1)  # a bit under the smallest dot's diameter
            txt = str(d["num"])
            tw, th = len(txt) * fs * 0.62, fs * 0.9
            def _clear_of_lines(rect):
                return not any(rect[0] - 2 <= x1_ + (x2_ - x1_) * k / 12 <= rect[2] + 2 and rect[1] - 2 <= y1_ + (y2_ - y1_) * k / 12 <= rect[3] + 2
                               for (x1_, y1_, x2_, y2_) in segs for k in range(13))
            chosen = None
            for strict in (True, False):  # first try spots that also stay off other dots, then relax
                for rr in range(0, 70):
                    for ai in (range(1) if rr == 0 else range(24)):
                        ox, oy = rr * math.cos(ai * math.pi / 12), rr * math.sin(ai * math.pi / 12)
                        cx_, cy_ = d["cx"] + ox, d["cy"] + oy
                        rect = (cx_ - tw / 2 - 1, cy_ - th / 2 - 1, cx_ + tw / 2 + 1, cy_ + th / 2 + 1)
                        if rect[0] < PX0 + 2 or rect[2] > W - 2 or rect[1] < PY0 + 2 or rect[3] > PY1 - 2:
                            continue
                        if any(_rects_overlap(rect, o) > 0 for o in occupied) or not _clear_of_lines(rect):
                            continue
                        if rr > 0:  # an offset number must sit fully outside its own dot
                            if _circle_rect_overlap(d["cx"], d["cy"], d["halo"] + 1, rect) > 0:
                                continue
                            if strict and any(_circle_rect_overlap(o["cx"], o["cy"], o["r"] + 1, rect) > 0 for o in pts if o is not d):
                                continue
                        chosen = (ox, oy, rect)
                        break
                    if chosen:
                        break
                if chosen:
                    break
            ox, oy, rect = chosen or (0.0, 0.0, (d["cx"] - tw / 2, d["cy"] - th / 2, d["cx"] + tw / 2, d["cy"] + th / 2))
            occupied.append(rect)
            moved = math.hypot(ox, oy)
            if moved == 0:
                style = f"font-size:{fs}px; font-weight:700; fill:#fff;"
            else:
                style = f"font-size:{fs}px; font-weight:700; paint-order:stroke; stroke:var(--bg-card); stroke-width:2.5px;"
                ux_, uy_ = ox / moved, oy / moved
                lend = moved - (tw / 2 * abs(ux_) + th / 2 * abs(uy_)) - 1
                leaders.append(f'<line x1="{d["cx"] + ux_ * (d["r"] + 1):.1f}" y1="{d["cy"] + uy_ * (d["r"] + 1):.1f}" '
                               f'x2="{d["cx"] + ux_ * lend:.1f}" y2="{d["cy"] + uy_ * lend:.1f}" stroke="var(--ink-mid)" stroke-width="0.8"/>')
            labels.append(f'<text x="{d["cx"] + ox:.1f}" y="{d["cy"] + oy + fs * 0.35:.1f}" text-anchor="middle" '
                          f'class="bar-label" style="{style}">{txt}</text>')
            continue
        bold = (d["q"] in ("win", "weak") or d["channel"] == top_spend) and not isnum
        sub = f'{fmt_money(d["spend"], sym)} \u00b7 {x_(d["a"])} {A["short"]} / {x_(d["b"])} {B["short"]}'
        compact = len(pts) > COMPACT_ABOVE
        w = len(d["disp"]) * (7.4 if bold else 7.0) if compact else max(len(d["disp"]) * (7.4 if bold else 7.0), len(sub) * 6.05)
        h = 15 if compact else 28
        base = d["r"] + 7
        extras = (0, 16, 32, 50, 70, 95, 125)
        if LEADER_ALL and not isnum:
            extras = (22, 34, 48, 64, 84, 108, 135)
        if isnum:
            w, h, base, extras, compact = len(d["disp"]) * 7.0 + 3, 13, d["r"] + 4, (0, 5, 10, 16, 24), True
        # 8 directions x increasing offsets; far placements get a leader line
        dirs = [(1, 0, "start"), (-1, 0, "end"), (0, -1, "middle"), (0, 1, "middle"),
                (0.7, -0.7, "start"), (-0.7, -0.7, "end"), (0.7, 0.7, "start"), (-0.7, 0.7, "end")]
        if ANGLE45:
            k = 0.7071
            below_diag = (d["cx"] - PX0) / (PX1 - PX0) > (PY1 - d["cy"]) / (PY1 - PY0)
            nw, se = (-k, -k, "end"), (k, k, "start")
            dirs = ([nw, se] if below_diag else [se, nw]) + [(k, -k, "start"), (-k, k, "end")]
            if LEADER_ALL and not isnum:
                extras = (14, 26, 40, 58, 80, 105, 135)
        best = None
        for ring, extra in enumerate(extras):
            for di, (ux, uy, anchor) in enumerate(dirs):
                g = base + extra
                ax, ay = d["cx"] + ux * g, d["cy"] + uy * g
                # text baseline so the 2-line block sits on the correct side of the anchor point
                ty = (ay + 4 if uy == 0 else (ay - 4 if uy < 0 else ay + 12)) if compact else \
                     (ay - 2 if uy == 0 else (ay - 16 if uy < 0 else ay + 12))
                tx = ax + ((4 if ux > 0 else -4) if ANGLE45 else 0)
                if ANGLE45:
                    ty = ay + 4 if compact else ay - 2
                x0 = tx if anchor == "start" else tx - w if anchor == "end" else tx - w / 2
                rect = (x0, ty - 12, x0 + w, ty - 12 + h)
                cost = ring * 40 + (di * 2.0 if not ANGLE45 else (0 if di == 0 else 150 + di))
                if rect[0] < PX0 + 2 or rect[2] > W - 2 or rect[1] < 0 or rect[3] > PY1 - 2:
                    cost += 1e6 + 1e3 * max(0, PX0 + 2 - rect[0], rect[2] - (W - 2), -rect[1], rect[3] - (PY1 - 2))
                for o in occupied:
                    cost += 10 * _rects_overlap(rect, o)
                for o in pts:
                    cost += _circle_rect_overlap(o["cx"], o["cy"], o["r"] + 2, rect)
                # keep this label off earlier leader lines, and its own leader off earlier labels
                def _inside(px, py, r_):
                    return r_[0] - 2 <= px <= r_[2] + 2 and r_[1] - 2 <= py <= r_[3] + 2
                for (x1_, y1_, x2_, y2_) in segs:
                    if any(_inside(x1_ + (x2_ - x1_) * k / 12, y1_ + (y2_ - y1_) * k / 12, rect) for k in range(13)):
                        cost += 400
                if ring > 0 or (LEADER_ALL and not isnum):
                    sx_, sy_ = d["cx"] + ux * (d["r"] + 1), d["cy"] + uy * (d["r"] + 1)
                    if any(_inside(sx_ + (ax - sx_) * k / 12, sy_ + (ay - sy_) * k / 12, o) for k in range(13) for o in occupied):
                        cost += 400
                    if any(_segs_cross((sx_, sy_, ax, ay), sg) for sg in segs):
                        cost += 600
                if best is None or cost < best[0]:
                    best = (cost, anchor, tx, ty, rect, ring, ax, ay, ux, uy)
        _, anchor, tx, ty, rect, ring, ax, ay, ux, uy = best
        if ring > 0 or (LEADER_ALL and not isnum):
            sx0, sy0 = d["cx"] + ux * (d["r"] + 1), d["cy"] + uy * (d["r"] + 1)
            segs.append((sx0, sy0, ax, ay))
            leaders.append(f'<line x1="{sx0:.1f}" y1="{sy0:.1f}" x2="{ax - ux*3:.1f}" y2="{ay - uy*3:.1f}" '
                           f'stroke="var(--ink-mid)" stroke-width="0.8" opacity="0.9"/>')
        occupied.append(rect)
        weight = "font-size: 12.5px; font-weight: 600;" if bold else "font-size: 12px;"
        if isnum:
            weight = "font-size: 11px; font-weight: 600; paint-order: stroke; stroke: var(--bg-card); stroke-width: 2.5px;"
        labels.append(f'<g><text x="{tx:.0f}" y="{ty:.0f}" text-anchor="{anchor}" class="bar-label" style="{weight}">{html.escape(d["disp"])}</text>'
                      + (f'<text x="{tx:.0f}" y="{ty+14:.0f}" text-anchor="{anchor}" class="bar-spend">{html.escape(sub)}</text>' if not compact else '') + '</g>')
    p.extend(bubbles)
    p.extend(leaders)
    p.extend(labels)
    # quadrant titles on top: cream outline copy underneath keeps them readable over dots
    for qx, qy, qcol, qtxt in qtitles:
        base = f'x="{qx:.0f}" y="{qy:.0f}" class="axis-label" text-anchor="middle"'
        p.append(f'<text {base} style="font-size:9.5px; font-weight:600; fill:var(--bg-card); stroke:var(--bg-card); '
                 f'stroke-width:3; stroke-linejoin:round;">{qtxt}</text>')
        p.append(f'<text {base} style="font-size:9.5px; font-weight:600; fill:{qcol};">{qtxt}</text>')
    if numbered:
        ly0 = PY1 + 72
        rows = len(numbered)
        p.append(f'<text x="40" y="{ly0}" class="axis-label" style="letter-spacing:0.1em;">CHANNELS &middot; SPEND &middot; '
                 f'{html.escape(A["short"].upper())} / {html.escape(B["short"].upper())} ROI</text>')
        for idx, d in enumerate(numbered):
            col, row = divmod(idx, rows)
            x0, y = 40, ly0 + 18 + row * 16
            c = QUADS[d["q"]]["color"]
            p.append(f'<text x="{x0}" y="{y}" class="bar-label" style="font-size:11px; font-weight:600; fill:{c};">{d["num"]}</text>')
            p.append(f'<text x="{x0+22}" y="{y}" class="bar-label" style="font-size:11px; font-weight:{600 if d["channel"] in keep else 400};">{html.escape(d["name"])}</text>')
            p.append(f'<text x="{x0+250}" y="{y}" class="bar-spend">{html.escape(fmt_money(d["spend"], sym))} &middot; {d["a"]:.2f} / {d["b"]:.2f}</text>')
        h_new = ly0 + 18 + rows * 16 + 8
        p[0] = p[0].replace(f'viewBox="0 0 {W} {H}"', f'viewBox="0 0 {W} {h_new}"')
    p.append("</svg>")
    return "\n".join(p), pts, medx, medy, top_spend


# --------------------------------------------------------------------------- page
PAGE_CSS = """
:root{%VARS%}
*{box-sizing:border-box;margin:0;padding:0}
html,body{background:var(--bg);color:var(--ink);font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:15px;line-height:1.55;-webkit-font-smoothing:antialiased}
.wrap{max-width:1180px;margin:0 auto;padding:48px 48px 80px}
.section-head{margin:56px 0 24px;display:flex;align-items:baseline;gap:16px}
.section-head:first-of-type{margin-top:8px}
.section-num{font-family:'IBM Plex Mono',monospace;font-size:11px;font-weight:500;letter-spacing:.14em;color:var(--ink-mute)}
h2{font-family:'Fraunces',Georgia,serif;font-weight:500;font-size:36px;letter-spacing:-.02em;line-height:1.1}
h2 em{font-style:italic;color:var(--ink-mid);font-weight:400}
.section-lead{font-family:'Fraunces',Georgia,serif;font-weight:300;font-size:18px;line-height:1.5;color:var(--ink-mid);margin-bottom:24px;max-width:780px}
.chart-wrap,.quad-wrap{background:var(--bg-card);border:1px solid var(--rule);padding:32px;margin-top:12px}
.chart-title{font-family:'Fraunces',Georgia,serif;font-weight:500;font-size:17px;margin-bottom:4px}
.chart-sub{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--ink-mute);letter-spacing:.05em;margin-bottom:22px;text-transform:uppercase}
.chart-legend{display:flex;flex-wrap:wrap;gap:18px;font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--ink-mid);margin-top:16px}
.chart-legend .swatch{display:inline-block;width:16px;height:8px;margin-right:6px;vertical-align:middle;opacity:.85}
.chart-legend .ci{display:inline-block;width:16px;height:1.5px;background:var(--ink);margin-right:6px;vertical-align:middle}
.quad-grid{display:grid;grid-template-columns:1fr 340px;gap:36px;align-items:start}
.quad-readout h4{font-family:'Fraunces',Georgia,serif;font-weight:500;font-size:18px;margin-bottom:14px;line-height:1.25}
.quad-readout .lead{font-family:'Fraunces',Georgia,serif;font-weight:300;font-size:15.5px;color:var(--ink-mid);line-height:1.5;margin-bottom:18px}
.quad-list{list-style:none}
.quad-list li{padding:10px 0;border-top:1px solid var(--rule);display:flex;align-items:baseline;gap:12px}
.quad-list li:first-child{border-top:none;padding-top:0}
.quad-list .pos{font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:.08em;text-transform:uppercase;padding:3px 8px;border-radius:2px;flex-shrink:0}
.pos.win{background:rgba(184,132,31,.2);color:var(--gold)}
.pos.unitb{background:var(--unit-b-soft);color:var(--unit-b)}
.pos.unita{background:var(--unit-a-soft);color:var(--unit-a)}
.pos.weak{background:rgba(139,41,20,.12);color:var(--danger)}
.quad-list .ch{font-weight:500;flex:1}
.note{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--ink-mute);margin-top:28px;line-height:1.6}
svg{display:block;max-width:100%;height:auto}
%SVGCSS%
@media (max-width:900px){.wrap{padding:28px 18px 56px}.quad-grid{grid-template-columns:1fr}h2{font-size:28px}}
"""


def build_page(data, A, B, sym, title, window, s1, s2, pts, medx, medy, top_spend, warnings):
    vars_ = "".join(f"{k}:{v};" for k, v in PALETTE.items())
    css = PAGE_CSS.replace("%VARS%", vars_).replace("%SVGCSS%", SVG_CLASS_CSS)
    css += ".quad-list li{flex-wrap:wrap}.section-lead{max-width:900px}.note li{margin:6px 0 6px 18px}"
    css += "@media(max-width:600px){.chart-wrap,.quad-wrap{padding:18px}.chart-wrap{overflow-x:auto}.chart-wrap svg{max-width:none;width:900px}.quad-grid{display:block;overflow-x:auto}.quad-grid>svg{max-width:none;width:640px}.quad-readout{margin-top:24px}.section-lead{font-size:17px}}"
    An, Bn = html.escape(A["name"]), html.escape(B["name"])
    pos = {"win": "Win-win", "a": f"{A['name']} lean", "b": f"{B['name']} lean", "weak": "Below median"}
    items = sorted(pts, key=lambda d: (QUAD_ORDER.index(d["q"]), -d["comb"]))
    li = "".join(f'<li><span class="pos {QUADS[d["q"]]["cls"]}">{html.escape(pos[d["q"]])}</span><span class="ch">{html.escape(d["name"])}</span></li>' for d in items)
    n_joint = sum(bool(d.get("joint")) for d in pts)
    if ILLUSTRATIVE:
        range_text = "Brackets show invented combined ranges to demonstrate the layout; they are not statistical credible intervals."
        source = "Illustrative data — not model results. Ranges have no probability or coverage interpretation."
    else:
        range_text = f"Brackets show the {CI}% joint credible interval from the verified aggregate where available. Missing combined intervals are explicitly labeled."
        source = f"Source: Recast MCP. {CI}% credible intervals use the aggregate's {CI_COLS[CI][0]}–{CI_COLS[CI][1]} posterior percentiles; no intervals are computed by summing marginal quantiles."
    if n_joint == 0:
        range_text = "No verified aggregate interval is available. Combined point estimates are shown without interval brackets."
    warns = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
    sizing = "Bubble sizes indicate shared channel spend; a minimum radius makes numbered dots readable." if NUMBER_INSIDE else "Bubble area is proportional to shared channel spend."
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,300..900;1,9..144,300..900&family=IBM+Plex+Mono:wght@300;400;500;600&family=IBM+Plex+Sans:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>{css}</style></head><body><main class="wrap">
<div class="section-head"><span class="section-num">§ 01</span><h2>Combined ROI, <em>by channel.</em></h2></div>
<p class="section-lead">Each bar stacks {An} and {Bn} ROI on one shared marketing budget, sorted by the combined return. {range_text}</p>
<div class="chart-wrap"><div class="chart-title">{An} + {Bn} — combined ROI by channel</div><div class="chart-sub">One spend base · two additive revenue outcomes</div>{s1}
<div class="chart-legend"><span><span class="swatch" style="background:var(--unit-a)"></span>{An} ROI</span><span><span class="swatch" style="background:var(--unit-b)"></span>{Bn} ROI</span></div></div>
<div class="section-head"><span class="section-num">§ 02</span><h2>Cross-unit positioning, <em>at a glance.</em></h2></div>
<p class="section-lead">Compare each channel's ROI across both units. The four groups describe relative positions against the channel medians; they are not profitability or significance tests.</p>
<div class="quad-wrap"><div class="quad-grid">{s2}<div class="quad-readout"><h4>How to read it</h4><p class="lead">{sizing} Dashed lines mark the unweighted channel medians ({x_(medx)} {An}; {x_(medy)} {Bn}). Win-win means at or above both medians, not a recommendation to increase spend.</p><ul class="quad-list">{li}</ul></div></div></div>
<div class="note"><p>{html.escape(source)} {html.escape(window)} · {html.escape(A.get('basis', 'total'))} ROI · Historical average returns, not marginal ROI or a budget plan.</p><ul>{warns}</ul></div>
</main></body></html>"""


def standalone_svg(svg):
    """Inline CSS vars + class styles so the SVG renders on its own (slides, docs)."""
    out = svg
    for k, v in PALETTE.items():
        out = out.replace(f"var({k})", v)
    out = out.replace(">", f"><style>{SVG_CLASS_CSS}</style>", 1).replace(
        "<svg ", '<svg style="background:#FBF8F2" ', 1)
    # SVG is XML: HTML-only named entities are not defined in standalone files.
    out = re.sub(r"&([A-Za-z][A-Za-z0-9]+);", lambda m: m[0] if m[1] in
                 {"amp", "lt", "gt", "quot", "apos"} else html.unescape(m[0]), out)
    if ILLUSTRATIVE:
        box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', out)
        width, height = map(float, box.groups())
        out = out.replace(box[0], f'viewBox="0 0 {width:g} {height+30:g}"')
        out = out.replace('</svg>', f'<text x="20" y="{height+18:g}" '
                          'font-family="sans-serif" font-size="11" fill="#4A453D">'
                          'Illustrative data — not model results. All values and ranges are invented.</text></svg>')
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv-a", required=True, help="ROI CSV for unit A (x-axis, first stack segment)")
    ap.add_argument("--csv-b", required=True, help="ROI CSV for unit B (y-axis, second stack segment)")
    ap.add_argument("--name-a", required=True, help='Display name for unit A (e.g. "Unit A")')
    ap.add_argument("--name-b", required=True, help='Display name for unit B (e.g. "Unit B")')
    ap.add_argument("--short-a", help='Short form of unit A for labels (default: first 4 letters)')
    ap.add_argument("--short-b", help='Short form of unit B for labels (default: first 4 letters)')
    ap.add_argument("--currency", default="$")
    ap.add_argument("--window", default="", help='e.g. "15 Aug 2024 -> 3 Oct 2026"')
    ap.add_argument("--basis", default="total", help="total or direct (label only)")
    ap.add_argument("--title", default="Cross-unit ROI")
    ap.add_argument("--csv-combined", help="ROI CSV from a verified aggregate of these exact A+B deployments")
    ap.add_argument("--combined-name", default="aggregate", help="aggregate dashboard slug, for labels")
    ap.add_argument("--joint-tol", type=float, default=0.05,
                    help="max relative gap between aggregate mean and summed means to trust the joint CI")
    ap.add_argument("--spend-tol", type=float, default=0.001,
                    help="rounding tolerance on shared spend (default 0.001); any mismatch stops rendering")
    ap.add_argument("--acronyms", default="",
                    help="comma-separated extra channel-name tokens to show in capitals (e.g. initialisms specific to this account)")
    ap.add_argument("--ci", type=int, choices=sorted(CI_COLS), default=50,
                    help="Credible interval for the bracket (default 50 = 25%%-75%%)")
    ap.add_argument("--label-extremes", type=int, default=0, help="label only top N + bottom N by combined ROI (+ outliers)")
    ap.add_argument("--label-top-spend", type=int, default=0, help="label only the N biggest-spend channels (+ outliers)")
    ap.add_argument("--leader-all", action="store_true", help="draw a leader line for every named label")
    ap.add_argument("--angle-45", action="store_true", help="labels prefer a 45-degree offset (NW below the diagonal, SE above)")
    ap.add_argument("--number-inside", action="store_true", help="center numbers inside their dots (implies --number-rest)")
    ap.add_argument("--number-rest", action="store_true", help="number unlabeled dots and list them under the plot")
    ap.add_argument("--dense", action="store_true", help="preset for charts with many channels (>10): --cap-outliers --label-top-spend 5 --leader-all --angle-45 --number-inside")
    ap.add_argument("--cap-outliers", action="store_true", help="size axes to non-outliers; pin outliers to the border")
    ap.add_argument("--illustrative", action="store_true", help="all inputs are invented demo values, not model results")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    global CI, JOINT_NAME, MIXED_CI, ILLUSTRATIVE
    ILLUSTRATIVE = a.illustrative
    CI = a.ci
    ACRONYMS.update(t.strip().lower() for t in a.acronyms.split(",") if t.strip())
    JOINT_NAME = a.combined_name
    A = {"name": a.name_a, "short": a.short_a or a.name_a[:4], "basis": a.basis}
    B = {"name": a.name_b, "short": a.short_b or a.name_b[:4], "basis": a.basis}
    joint = read_roi_csv(a.csv_combined) if a.csv_combined else None
    data, warnings = merge(read_roi_csv(a.csv_a), read_roi_csv(a.csv_b), joint, a.joint_tol, (A["name"], B["name"]), a.spend_tol)
    nj = sum(1 for m in data if m.get("joint"))
    MIXED_CI = 0 < nj < len(data)
    if len(data) < 2:
        sys.exit("STOP: Need at least 2 shared channels with spend.")
    s1 = stacked_svg(data, A, B, a.currency)
    global LABEL_EXTREMES, CAP_OUTLIERS, LABEL_TOP_SPEND, NUMBER_REST, LEADER_ALL, ANGLE45, NUMBER_INSIDE
    if a.dense:  # individual flags still win where given
        a.cap_outliers = a.leader_all = a.angle_45 = a.number_inside = True
        a.label_top_spend = a.label_top_spend or 5
    LABEL_EXTREMES, CAP_OUTLIERS = a.label_extremes, a.cap_outliers
    LABEL_TOP_SPEND, NUMBER_REST, LEADER_ALL, ANGLE45 = a.label_top_spend, a.number_rest or a.number_inside, a.leader_all, a.angle_45
    NUMBER_INSIDE = a.number_inside
    s2, pts, medx, medy, top = quadrant_svg(data, A, B, a.currency)
    os.makedirs(a.out_dir, exist_ok=True)
    with open(os.path.join(a.out_dir, "cross_unit_roi.html"), "w") as f:
        f.write(build_page(data, A, B, a.currency, a.title, a.window, s1, s2, pts, medx, medy, top, warnings))
    with open(os.path.join(a.out_dir, "combined_roi_stacked.svg"), "w") as f:
        f.write(standalone_svg(s1))
    with open(os.path.join(a.out_dir, "cross_unit_quadrant.svg"), "w") as f:
        f.write(standalone_svg(s2))
    slug = lambda t: "_".join(t.lower().split())
    qname = {"win": "win_win", "a": f"{slug(A['name'])}_lean", "b": f"{slug(B['name'])}_lean", "weak": "below_median"}
    with open(os.path.join(a.out_dir, "cross_unit_roi_data.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["channel", "spend", "roi_a", f"roi_a_lo{CI}", f"roi_a_hi{CI}", "roi_b", f"roi_b_lo{CI}", f"roi_b_hi{CI}",
                    "roi_combined", ("illustrative_range_low" if ILLUSTRATIVE else f"roi_combined_lo{CI}"), ("illustrative_range_high" if ILLUSTRATIVE else f"roi_combined_hi{CI}"), "ci_method", "quadrant", "data_kind"])
        for d in pts:
            w.writerow([d["channel"], round(d["spend"], 2), *((round(d[k], 4) if d[k] is not None else "") for k in
                        ("a", "a_lo", "a_hi", "b", "b_lo", "b_hi", "comb", "comb_lo", "comb_hi")),
                        ("illustrative" if ILLUSTRATIVE else "joint") if d.get("joint") else "unavailable", qname[d["q"]],
                        "illustrative_not_model_results" if ILLUSTRATIVE else "model_results"])
    for wmsg in warnings:
        print("WARNING:", wmsg)
    print("Rank | channel | combined [CI] | quadrant")
    for i, d in enumerate(pts, 1):
        print(f"{i:>2} | {d['channel']} | {d['comb']:.2f} | {qname[d['q']]}")
    print(f"medians: A={medx:.2f} B={medy:.2f}")
    print("wrote:", a.out_dir)


if __name__ == "__main__":
    main()
