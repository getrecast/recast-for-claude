#!/usr/bin/env python3
"""
Channel mROI · Stock-Picker View — build script.

Fires three compute_insights_overview reports (current 7d, prior 7d, prior 30d)
and renders a ranked per-channel mROI table with WoW + MoM deltas.

Stdlib only. Python 3.10+.

Usage:
    python3 <skill_dir>/scripts/build.py my-config.json
    python3 <skill_dir>/scripts/build.py my-config.json --rebuild

Run from your own working folder: the config, ./data/ cache, output HTML and
.env are all resolved against the current directory.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = SCRIPTS_DIR.parent / "assets" / "template.html"


def import_shared_runner():
    if (SCRIPTS_DIR / "recast_runner.py").exists():
        sys.path.insert(0, str(SCRIPTS_DIR))
        import recast_runner
        return recast_runner
    print("[BLOCK] recast_runner.py is missing from the skill's scripts/ folder -> Reinstall or update the Recast plugin", file=sys.stderr)
    sys.exit(1)


rr = import_shared_runner()
rr.require_python_version((3, 10))
REQUIRED_REPORT_TYPES = ["compute_insights_overview"]


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def load_dotenv(path):
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def api(method, path, token, base, body=None, accept="application/json"):
    url = base.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", accept)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace") if hasattr(e, "read") else str(e)
        die(f"API {method} {path} failed ({e.code}): {body_text}")


def get_json(path, token, base):
    return json.loads(api("GET", path, token, base))


def post_json(path, body, token, base):
    return json.loads(api("POST", path, token, base, body=body))


def num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def resolve_kpi(client_slug, kpi_name, token, base):
    print(f"[1/5] Looking up KPI '{kpi_name}'...", flush=True)
    resp = get_json(f"/clients/{client_slug}/kpis", token, base)
    items = resp if isinstance(resp, list) else resp.get("data") or resp.get("kpis") or []
    for k in items:
        if k.get("name") == kpi_name:
            # Legacy API shape: depvar_configurations[].deployment_id
            deps = k.get("depvar_configurations") or []
            if deps:
                return str(deps[0]["deployment_id"])
            # Current API shape: depvars[].slug — resolve the active deployment by slug
            depvars = k.get("depvars") or []
            if not depvars:
                die(f"KPI '{kpi_name}' has no depvars. Confirm the model is active.")
            depvar_slug = depvars[0]["slug"]
            all_deps = get_json(f"/clients/{client_slug}/deployments", token, base)
            dep_items = all_deps if isinstance(all_deps, list) else all_deps.get("data") or all_deps.get("deployments") or []
            for d in dep_items:
                full = get_json(f"/clients/{client_slug}/deployments/{d['id']}", token, base)
                if full.get("dashboard_slug") == depvar_slug and full.get("active"):
                    return str(full["id"])
            die(f"KPI '{kpi_name}': no active deployment found for its depvar slug. Confirm the model is active.")
    available = ", ".join(k.get("name", "?") for k in items)
    die(f"KPI '{kpi_name}' not found. Available: {available}")


def get_deployment(client_slug, deployment_id, token, base):
    print(f"[2/5] Fetching deployment {deployment_id}...", flush=True)
    return get_json(
        f"/clients/{client_slug}/deployments/{deployment_id}?extra_fields=spend_channels_labels",
        token, base,
    )


def fire_overview(client_slug, deployment_id, start_date, end_date, token, base, label):
    body = {
        "form": {
            "report_type": "compute_insights_overview",
            "deployment_id": deployment_id,
            "start_date": start_date,
            "end_date": end_date,
        },
        "show_in_ui": False,
    }
    resp = post_json(f"/clients/{client_slug}/reports", body, token, base)
    return str(resp["id"])


def poll(client_slug, report_id, token, base, timeout=600):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = get_json(f"/clients/{client_slug}/reports/{report_id}", token, base)
        status = r.get("status")
        if status == "success":
            return r
        if status == "error":
            die(f"Report {report_id} errored: {r.get('error', '(no detail)')}")
        time.sleep(15)
    die(f"Report {report_id} polling timed out after {timeout}s.")


def tier_for(mroi):
    if mroi is None:
        return None
    if mroi >= 5.0:
        return "strong"
    if mroi >= 2.0:
        return "healthy"
    return "saturating"


def pct_delta(curr, prev):
    if curr is None or prev is None or prev == 0:
        return None
    return (curr - prev) / prev * 100


def build_payload(curr_7d, prev_7d, prev_30d_ago_7d):
    rows = []
    for ch, c in curr_7d.items():
        p7 = prev_7d.get(ch, {})
        p30 = prev_30d_ago_7d.get(ch, {})
        rows.append({
            "channel": ch,
            "mroi": c["mroi"],
            "roi": c["roi"],
            "spend": c["spend"],
            "wow": pct_delta(c["mroi"], p7.get("mroi")),
            "mom": pct_delta(c["mroi"], p30.get("mroi")),
            "tier": tier_for(c["mroi"]),
        })
    # Sort by mROI descending
    rows.sort(key=lambda r: r["mroi"] if r["mroi"] is not None else -1, reverse=True)
    spends = [r["spend"] for r in rows if r["spend"] is not None]
    total_spend = sum(spends)
    rows_with_roi_and_spend = [r for r in rows if r["roi"] is not None and r["spend"] is not None]
    roi_weighted_spend = sum(r["roi"] * r["spend"] for r in rows_with_roi_and_spend)
    blended_roi = roi_weighted_spend / total_spend if total_spend > 0 else 0
    mrois = [r["mroi"] for r in rows if r["mroi"] is not None]
    avg_mroi = sum(mrois) / len(mrois) if mrois else 0
    saturating = sum(1 for r in rows if r["tier"] == "saturating")
    return {
        "rows": rows,
        "summary": {
            "total_spend": total_spend,
            "blended_roi": blended_roi,
            "avg_mroi": avg_mroi,
            "saturating": saturating,
            "total_channels": len(rows),
        },
    }


def render(template_path, output_path, payload, config, model_date):
    print(f"[5/5] Rendering → {output_path}", flush=True)
    html = template_path.read_text()
    replacements = {
        "{{BRAND_NAME}}": config["brand"]["name"],
        "{{PAGE_TITLE}}": config.get("page_title", "Channel mROI · Stock-Picker View"),
        "{{KPI_NAME}}": config["kpi_name"],
        "{{PRIMARY_COLOR}}": config["brand"].get("primary_color", "#E37C65"),
        "{{ACCENT_COLOR}}": config["brand"].get("accent_color", "#161614"),
        "{{MODEL_END_DATE}}": model_date,
        "{{REAL_DATA_JSON}}": json.dumps(payload),
    }
    for k, v in replacements.items():
        html = html.replace(k, v)
    output_path.write_text(html)


def channels_from_overview_downloads(overview):
    return {
        name: {
            "roi": ch.get("roi"),
            "mroi": ch.get("mroi"),
            "spend": ch.get("spend"),
        }
        for name, ch in overview["channels"].items()
    }


def _overview_record(client, client_slug, label, form, out_dir):
    report_id = rr.create_report(client, client_slug, form)
    report = rr.poll_report(client, client_slug, report_id)
    csvs = rr.download_report_csvs(client, client_slug, report, out_dir / label)
    return rr.overview_report_record(label, report, form, csvs)


def build_with_client(config, client, rebuild=False):
    rr.validate_config(config, required=("client_slug", "kpi_name", "brand.name"))
    client_slug = config["client_slug"]
    kpi_name = config["kpi_name"]
    data_dir = Path(config.get("data_dir", "./data")).expanduser().resolve()
    output_path = Path(config.get("output_path", "./channel-mroi.html")).expanduser().resolve()
    template_path = TEMPLATE_PATH
    cache = data_dir / "manifest.json"

    deployment_id = rr.resolve_kpi(client, client_slug, kpi_name)
    deployment = rr.get_deployment(client, client_slug, deployment_id)
    model_date = rr.deployment_model_date(deployment)
    model_end = dt.date.fromisoformat(model_date)
    windows = {
        "curr_7d": (model_end - dt.timedelta(days=7), model_end),
        "prev_7d": (model_end - dt.timedelta(days=14), model_end - dt.timedelta(days=7)),
        "prev_30d_ago": (model_end - dt.timedelta(days=37), model_end - dt.timedelta(days=30)),
    }
    forms = []
    for label, (start_d, end_d) in windows.items():
        start = rr.clamp_start_date(start_d.isoformat(), deployment)
        end = end_d.isoformat()
        forms.append({
            "report_type": "compute_insights_overview",
            "deployment_id": deployment_id,
            "start_date": start,
            "end_date": end,
        })
    cache_key = rr.build_cache_key("channel-mroi", config, deployment_id, forms)

    if cache.exists() and not rebuild:
        print("Using cached data (pass --rebuild to refresh).", flush=True)
        data, manifest = rr.load_cached_data(cache, cache_key)
        curr_7d = data["curr_7d"]
        prev_7d = data["prev_7d"]
        prev_30d_ago = data["prev_30d_ago"]
        model_date = data["model_date"]
    else:
        print("[3/5] Firing 3 compute_insights_overview reports...", flush=True)
        reports = []
        for label, form in zip(windows, forms):
            reports.append(_overview_record(client, client_slug, label, form, data_dir / "reports"))
        print("[4/5] Downloaded overview CSVs.", flush=True)
        overview_by_label = {record["label"]: record["overview"] for record in reports}
        curr_7d = channels_from_overview_downloads(overview_by_label["curr_7d"])
        prev_7d = channels_from_overview_downloads(overview_by_label["prev_7d"])
        prev_30d_ago = channels_from_overview_downloads(overview_by_label["prev_30d_ago"])
        manifest = rr.make_manifest(
            "channel-mroi",
            config,
            deployment_id,
            cache_key,
            reports,
            {
                "curr_7d": curr_7d,
                "prev_7d": prev_7d,
                "prev_30d_ago": prev_30d_ago,
                "model_date": model_date,
            },
        )
        rr.write_manifest(cache, manifest)

    if not curr_7d:
        rr.block("No channel data returned from overview CSV downloads", "Confirm the model has active channels with spend")
    payload = build_payload(curr_7d, prev_7d, prev_30d_ago)
    render(template_path, output_path, payload, config, model_date)
    rr.reconcile_rendered_payload(
        output_path,
        payload,
        required_paths=("rows", "summary.total_spend", "summary.total_channels"),
        disallowed_markers=("Math.random", "mock fallback", "Synthetic"),
    )
    print(f"✓ Done. Open: {output_path}", flush=True)
    return {"output_path": str(output_path), "manifest": manifest, "payload": payload}


def probe_report_types(config, client):
    return rr.probe_report_types(client, config, REQUIRED_REPORT_TYPES, template_path=TEMPLATE_PATH)


def run_check(config, token):
    """Preflight (--check): validate token, API access, KPI, and deployment shape.

    Read-only — fires no report, writes nothing, never prints the token.
    """
    base = rr.resolve_api_base()
    client_slug = config["client_slug"]
    kpi_name = config["kpi_name"]
    print(f"Preflight check — client '{client_slug}', KPI '{kpi_name}'", flush=True)
    resp = get_json(f"/clients/{client_slug}/kpis", token, base)
    items = resp if isinstance(resp, list) else resp.get("data") or resp.get("kpis") or []
    print(f"  OK   API token accepted; {len(items)} KPI(s) visible on this client")
    deployment_id = resolve_kpi(client_slug, kpi_name, token, base)
    print(f"  OK   KPI resolved to active deployment {deployment_id}")
    deployment = get_json(
        f"/clients/{client_slug}/deployments/{deployment_id}?extra_fields=spend_channels_labels",
        token, base,
    )
    model_date = deployment.get("model_date") or deployment.get("model_end_date") or deployment.get("end_date") or ""
    if not model_date:
        die("Deployment has no model end date (checked model_date, model_end_date, end_date). "
            "The API shape may have changed — see references/api-reference.md.")
    print(f"  OK   Model end date: {model_date}")
    channels = deployment.get("spend_channels_labels") or []
    if channels:
        print(f"  OK   {len(channels)} spend channel(s) on the deployment")
    else:
        print("  WARN No spend_channels_labels returned — the build may fail at the report step")
    if not TEMPLATE_PATH.exists():
        die("template.html missing from the skill's assets/ folder — reinstall or update the Recast plugin.")
    print("  OK   template.html present")
    print()
    print("Note: this check cannot verify report-type activation. If the build later fails")
    print("with 'is not a supported report_type', run this report once from the Recast UI")
    print("first (see the skill's Troubleshooting section), then re-run build.py.")
    print()
    print("Preflight passed. Next: python3 <skill_dir>/scripts/build.py <your-config.json>")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("--check", action="store_true", help="validate setup and API access without building the report")
    parser.add_argument("--probe-report-types", action="store_true", help="create minimal hidden reports to verify report-type activation")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()

    rr.load_dotenv(Path.cwd() / ".env")
    token_from_env = os.environ.get("RECAST_PAT", "")
    token = rr.validate_token(token_from_env)
    config = rr.load_config(Path(args.config).resolve(), required=("client_slug", "kpi_name", "brand.name"))
    client = rr.RecastClient(token)

    if args.check and args.probe_report_types:
        rr.block("Choose either --check or --probe-report-types, not both", "--check is read-only; --probe-report-types creates reports")
    if args.check:
        result = rr.preflight_check(client, config, template_path=TEMPLATE_PATH)
        print(f"Preflight check — client '{result['client_slug']}', KPI '{result['kpi_name']}'")
        print(f"  OK   KPI resolved to active deployment {result['deployment_id']}")
        print(f"  OK   Model end date: {result['model_date']}")
        print(f"  OK   {len(result['channels'])} spend channel(s) on the deployment")
        print("  OK   template.html present")
        print("Preflight passed. Next: python3 <skill_dir>/scripts/build.py <your-config.json>")
        return
    if args.probe_report_types:
        result = probe_report_types(config, client)
        print(f"Probe created {len(result['created'])} hidden report(s).")
        return
    build_with_client(config, client, rebuild=args.rebuild)


if __name__ == "__main__":
    rr.exit_block(main)
