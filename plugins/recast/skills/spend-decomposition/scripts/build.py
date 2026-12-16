#!/usr/bin/env python3
"""
Spend Decomposition Waterfall — build script.

Fires compute_insights_overview + compute_marketing_vs_baseline at the
configured window and renders a baseline + per-channel waterfall.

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


def api(method, path, token, base, body=None):
    url = base.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode(errors="replace") if hasattr(e, "read") else str(e)
        die(f"API {method} {path} failed ({e.code}): {body_text}")


def num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def resolve_kpi(client_slug, kpi_name, token, base):
    print(f"[1/5] Looking up KPI '{kpi_name}'...", flush=True)
    resp = api("GET", f"/clients/{client_slug}/kpis", token, base)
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
            all_deps = api("GET", f"/clients/{client_slug}/deployments", token, base)
            dep_items = all_deps if isinstance(all_deps, list) else all_deps.get("data") or all_deps.get("deployments") or []
            for d in dep_items:
                full = api("GET", f"/clients/{client_slug}/deployments/{d['id']}", token, base)
                if full.get("dashboard_slug") == depvar_slug and full.get("active"):
                    return str(full["id"])
            die(f"KPI '{kpi_name}': no active deployment found for its depvar slug. Confirm the model is active.")
    available = ", ".join(k.get("name", "?") for k in items)
    die(f"KPI '{kpi_name}' not found. Available: {available}")


def get_deployment(client_slug, deployment_id, token, base):
    print(f"[2/5] Fetching deployment {deployment_id}...", flush=True)
    return api("GET", f"/clients/{client_slug}/deployments/{deployment_id}?extra_fields=spend_channels_labels", token, base)


def fire_report(report_type, form, client_slug, token, base):
    resp = api("POST", f"/clients/{client_slug}/reports", token, base, body={
        "form": {"report_type": report_type, **form}, "show_in_ui": False,
    })
    return str(resp["id"])


def poll(client_slug, report_id, token, base, timeout=600):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = api("GET", f"/clients/{client_slug}/reports/{report_id}", token, base)
        status = r.get("status")
        if status == "success":
            return r
        if status == "error":
            die(f"Report {report_id} errored: {r.get('error', '(no detail)')}")
        time.sleep(15)
    die(f"Report {report_id} polling timed out after {timeout}s.")


def build_payload(channels, baseline, primary_color):
    items = [{"label": "Organic baseline", "value": baseline, "color": "#9a958d", "type": "baseline"}]
    sorted_channels = sorted(channels.items(), key=lambda kv: kv[1]["impact"] or 0, reverse=True)
    for ch, c in sorted_channels:
        if (c["impact"] or 0) > 0:
            items.append({"label": ch, "value": c["impact"], "color": primary_color, "type": "channel"})
    total = sum(i["value"] for i in items)
    total_spend = sum((c["spend"] or 0) for c in channels.values())
    incremental = total - baseline
    return {
        "items": items,
        "total": total,
        "summary": {
            "baseline": baseline,
            "incremental": incremental,
            "total_spend": total_spend,
            "blended_roi": (incremental / total_spend) if total_spend > 0 else 0,
        },
    }


def render(template_path, output_path, payload, config, period_start, period_end):
    print(f"[5/5] Rendering → {output_path}", flush=True)
    html = template_path.read_text()
    replacements = {
        "{{BRAND_NAME}}": config["brand"]["name"],
        "{{PAGE_TITLE}}": config.get("page_title", "Spend Decomposition Waterfall"),
        "{{KPI_NAME}}": config["kpi_name"],
        "{{PRIMARY_COLOR}}": config["brand"].get("primary_color", "#E37C65"),
        "{{ACCENT_COLOR}}": config["brand"].get("accent_color", "#161614"),
        "{{PERIOD_START}}": period_start,
        "{{PERIOD_END}}": period_end,
        "{{REAL_DATA_JSON}}": json.dumps(payload),
    }
    for k, v in replacements.items():
        html = html.replace(k, v)
    output_path.write_text(html)


def build_with_client(config, client, rebuild=False):
    rr.validate_config(config, required=("client_slug", "kpi_name", "brand.name"))
    client_slug = config["client_slug"]
    kpi_name = config["kpi_name"]
    window = int(config.get("window_days", 30))
    data_dir = Path(config.get("data_dir", "./data")).expanduser().resolve()
    output_path = Path(config.get("output_path", "./spend-decomposition.html")).expanduser().resolve()
    template_path = TEMPLATE_PATH
    cache = data_dir / "manifest.json"

    deployment_id = rr.resolve_kpi(client, client_slug, kpi_name)
    deployment = rr.get_deployment(client, client_slug, deployment_id)
    model_date = rr.deployment_model_date(deployment)
    period_start, period_end = rr.window_dates(model_date, window, deployment=deployment)
    form = {
        "report_type": "compute_insights_overview",
        "deployment_id": deployment_id,
        "start_date": period_start,
        "end_date": period_end,
    }
    cache_key = rr.build_cache_key("spend-decomposition", config, deployment_id, [form])

    if cache.exists() and not rebuild:
        print("Using cached data (pass --rebuild to refresh).", flush=True)
        data, manifest = rr.load_cached_data(cache, cache_key)
        channels = data["channels"]
        baseline = data["baseline"]
        period_start = data["start"]
        period_end = data["end"]
    else:
        print(f"[3/5] Firing compute_insights_overview for {period_start} -> {period_end}...", flush=True)
        report_id = rr.create_report(client, client_slug, form)
        print(f"[4/5] Polling report {report_id} and downloading CSVs...", flush=True)
        report = rr.poll_report(client, client_slug, report_id)
        csvs = rr.download_report_csvs(client, client_slug, report, data_dir / "overview")
        record = rr.overview_report_record("overview", report, form, csvs)
        overview = record["overview"]
        channels = {
            name: {"impact": ch.get("impact") or 0, "spend": ch.get("spend") or 0}
            for name, ch in overview["channels"].items()
        }
        baseline = overview["baseline"]
        manifest = rr.make_manifest(
            "spend-decomposition",
            config,
            deployment_id,
            cache_key,
            [record],
            {
                "channels": channels,
                "baseline": baseline,
                "start": period_start,
                "end": period_end,
                "model_date": model_date,
            },
        )
        rr.write_manifest(cache, manifest)

    if not channels:
        rr.block("No channel data returned from overview CSV downloads", "Confirm the model has active channels with spend in this window")

    if baseline is None:
        rr.block(
            "The overview report returned no baseline, so the waterfall cannot be drawn",
            "Confirm the model reports a baseline for this window, then rerun with --rebuild",
        )
    payload = build_payload(channels, baseline, config["brand"].get("primary_color", "#E37C65"))
    render(template_path, output_path, payload, config, period_start, period_end)
    rr.reconcile_rendered_payload(
        output_path,
        payload,
        required_paths=("items", "total", "summary.baseline", "summary.total_spend"),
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
    resp = api("GET", f"/clients/{client_slug}/kpis", token, base)
    items = resp if isinstance(resp, list) else resp.get("data") or resp.get("kpis") or []
    print(f"  OK   API token accepted; {len(items)} KPI(s) visible on this client")
    deployment_id = resolve_kpi(client_slug, kpi_name, token, base)
    print(f"  OK   KPI resolved to active deployment {deployment_id}")
    deployment = api(
        "GET",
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
        print(f"Preflight check — client '{result['client_slug']}', KPI '{result['kpi_name']}'", flush=True)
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
