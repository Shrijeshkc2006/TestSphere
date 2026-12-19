"""
Downloadable Project Analysis Report generator (HTML, PDF, and structured JSON).

Stores generated reports inside `ARTIFACT_DIR/projects/<project_id>/analysis/`
and renders:
- report.json: complete structured analysis data
- report.html: standalone responsive report covering all 8 sections
- report.pdf: multi-page print-layout PDF rendered via Playwright Chromium
  (with deterministic pure-Python minimal PDF fallback if Chromium is unavailable)
"""
import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

import structlog
from jinja2 import Environment, select_autoescape

from app.config import settings
from app.services.playwright_connectivity import _run_node_playwright_script

log = structlog.get_logger()

_PROJECT_REPORT_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>TestSphere Project Analysis — {{ report.overview.project_name }}</title>
<style>
  :root {
    --bg: #0f1216; --card: #161b22; --elevated: #1c222b;
    --border: #2b323d; --text: #e6edf3; --muted: #8b949e;
    --accent: #6366f1; --green: #22c55e; --amber: #f59e0b; --red: #ef4444;
  }
  @media print {
    :root {
      --bg: #ffffff; --card: #ffffff; --elevated: #f6f8fa;
      --border: #d0d7de; --text: #111827; --muted: #4b5563;
      --accent: #4338ca; --green: #15803d; --amber: #b45309; --red: #b91c1c;
    }
    body { padding: 0; font-size: 11px; }
    .section { break-inside: avoid-page; }
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); padding: 28px 34px; line-height: 1.5; font-size: 13px;
  }
  h1 { font-size: 22px; font-weight: 700; margin-bottom: 4px; }
  h2 {
    font-size: 15px; font-weight: 600; color: var(--text);
    border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-bottom: 12px;
  }
  h3 { font-size: 13px; font-weight: 600; margin: 12px 0 6px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  code, pre, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px; }
  .header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 22px; padding-bottom: 16px; border-bottom: 1px solid var(--border); }
  .sub { color: var(--muted); font-size: 12px; }
  .badge {
    display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11px;
    font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; border: 1px solid var(--border);
  }
  .badge-strong_match, .badge-matched, .badge-high { color: var(--green); border-color: var(--green); }
  .badge-partial_match, .badge-partial, .badge-medium { color: var(--amber); border-color: var(--amber); }
  .badge-weak_match, .badge-mismatch, .badge-conflict, .badge-unable_to_determine { color: var(--red); border-color: var(--red); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 10px; margin-bottom: 18px; }
  .stat { background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; }
  .stat-k { font-size: 11px; color: var(--muted); margin-bottom: 2px; }
  .stat-v { font-size: 17px; font-weight: 700; }
  .section { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 16px 18px; margin-bottom: 16px; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12px; }
  th, td { text-align: left; padding: 7px 9px; border-bottom: 1px solid var(--border); vertical-align: top; }
  th { color: var(--muted); font-weight: 600; font-size: 11px; text-transform: uppercase; background: var(--elevated); }
  ul { padding-left: 18px; margin: 6px 0; }
  li { margin-bottom: 4px; }
  .tree { background: var(--elevated); border: 1px solid var(--border); border-radius: 6px; padding: 12px; overflow-x: auto; white-space: pre; font-size: 11px; max-height: 280px; }
  .warn { background: var(--elevated); border-left: 3px solid var(--amber); padding: 8px 12px; margin: 8px 0; border-radius: 4px; }
  .muted { color: var(--muted); }
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>Project Analysis Report — {{ report.overview.project_name }}</h1>
      <div class="sub">
        Target URL: <code>{{ report.overview.target_url }}</code> ·
        Archive: <code>{{ report.overview.zip_filename or 'No archive supplied' }}</code> ·
        Generated: {{ report.metadata.generated_at }}
      </div>
    </div>
    <div>
      <span class="badge badge-{{ report.match_validation.match_status }}">
        {{ report.match_validation.match_status.replace('_', ' ') }} ({{ report.match_validation.confidence }}%)
      </span>
    </div>
  </div>

  <!-- 1. Overview -->
  <div class="section">
    <h2>1. Project Overview &amp; ZIP-vs-URL Validation</h2>
    <div class="grid">
      <div class="stat"><div class="stat-k">Frameworks</div><div class="stat-v" style="font-size:14px;">{{ report.overview.framework_summary or 'Unknown' }}</div></div>
      <div class="stat"><div class="stat-k">Source Files</div><div class="stat-v">{{ report.overview.counts.source_files }}</div></div>
      <div class="stat"><div class="stat-k">Routes (Static / Live)</div><div class="stat-v">{{ report.overview.counts.static_routes }} / {{ report.overview.counts.live_pages }}</div></div>
      <div class="stat"><div class="stat-k">API Endpoints</div><div class="stat-v">{{ report.overview.counts.api_endpoints }}</div></div>
      <div class="stat"><div class="stat-k">Live UI Elements</div><div class="stat-v">{{ report.overview.counts.live_elements }}</div></div>
      <div class="stat"><div class="stat-k">Unique Selectors</div><div class="stat-v">{{ report.overview.counts.unique_selectors }}</div></div>
    </div>
    <p><strong>Match Summary:</strong> {{ report.match_validation.summary }}</p>
    {% if report.match_validation.supporting_evidence %}
      <h3>Supporting Evidence</h3>
      <ul>{% for item in report.match_validation.supporting_evidence %}<li>{{ item }}</li>{% endfor %}</ul>
    {% endif %}
    {% if report.match_validation.conflicting_evidence %}
      <h3>Conflicting Evidence</h3>
      <ul>{% for item in report.match_validation.conflicting_evidence %}<li style="color:var(--red);">{{ item }}</li>{% endfor %}</ul>
    {% endif %}
    {% if report.match_validation.missing_evidence %}
      <h3>Missing / Unverified Signals</h3>
      <ul>{% for item in report.match_validation.missing_evidence %}<li class="muted">{{ item }}</li>{% endfor %}</ul>
    {% endif %}
  </div>

  <!-- 2. Project Structure -->
  <div class="section">
    <h2>2. Project Structure, Stack &amp; Dependencies</h2>
    <p>
      <strong>Package Manager:</strong> <code>{{ report.project_structure.package_manager }}</code> ·
      <strong>Languages:</strong>
      {% for lang, cnt in report.project_structure.languages.items() %}{{ lang }} ({{ cnt }}){% if not loop.last %}, {% endif %}{% endfor %}
    </p>
    {% if report.project_structure.entry_points %}
      <h3>Entry Points</h3>
      <table>
        <thead><tr><th>Kind</th><th>Path</th><th>Role</th></tr></thead>
        <tbody>
          {% for ep in report.project_structure.entry_points %}
          <tr><td><code>{{ ep.kind }}</code></td><td><code>{{ ep.path }}</code></td><td>{{ ep.role }}</td></tr>
          {% endfor %}
        </tbody>
      </table>
    {% endif %}
    {% if report.project_structure.dependencies %}
      <h3>Dependencies (Top {{ [report.project_structure.dependencies|length, 40]|min }} of {{ report.project_structure.dependencies|length }})</h3>
      <table>
        <thead><tr><th>Package</th><th>Version</th><th>Scope</th><th>Source Manifest</th></tr></thead>
        <tbody>
          {% for dep in report.project_structure.dependencies[:40] %}
          <tr><td><code>{{ dep.name }}</code></td><td><code>{{ dep.version }}</code></td><td>{{ dep.scope }}</td><td><code>{{ dep.source_file }}</code></td></tr>
          {% endfor %}
        </tbody>
      </table>
    {% endif %}
    {% if report.project_structure.environment_files %}
      <h3>Environment Config Filenames (Secrets Redacted)</h3>
      <p><code>{{ report.project_structure.environment_files | join(', ') }}</code></p>
    {% endif %}
  </div>

  <!-- 3. Pages & Routes -->
  <div class="section">
    <h2>3. Pages &amp; Routes</h2>
    <table>
      <thead><tr><th>Route</th><th>Status</th><th>HTTP</th><th>Page Title</th><th>Static Source</th><th>Connected Components</th></tr></thead>
      <tbody>
        {% for row in report.pages_and_routes.combined %}
        <tr>
          <td><code>{{ row.route }}</code></td>
          <td><code>{{ row.accessibility_status or ('auth_required' if row.auth_restricted else 'explored') }}</code></td>
          <td>{{ row.http_status or '—' }}</td>
          <td>{{ row.title or '—' }}</td>
          <td><code>{{ row.static_source or 'Runtime link' }}</code></td>
          <td>{{ (row.connected_components or []) | join(', ') or '—' }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  <!-- 4. API Inventory -->
  <div class="section">
    <h2>4. API Inventory (Read-Only Verified vs Static Source)</h2>
    <p class="sub" style="margin-bottom:8px;">
      Mutating requests sent during discovery: <strong>{{ report.api_inventory.mutating_requests_sent | default(0) }}</strong>.
      HTTP method + path matching prevents GET responses from marking uncalled POST/PUT/DELETE routes as live.
    </p>
    <table>
      <thead><tr><th>Method</th><th>Path</th><th>Verification Status</th><th>Auth</th><th>Live HTTP</th><th>DB Models</th></tr></thead>
      <tbody>
        {% for api in report.api_inventory.endpoints[:60] %}
        <tr>
          <td><code>{{ api.method }}</code></td>
          <td><code>{{ api.path }}</code></td>
          <td><code>{{ api.verification_status or 'source_only' }}</code></td>
          <td>{{ 'Required' if api.auth_required else 'Public / Unspecified' }}</td>
          <td>{{ api.observed_status or 'Not called' }}</td>
          <td><code>{{ (api.related_db_models or []) | join(', ') or '—' }}</code></td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  <!-- 5. UI Element Inventory -->
  <div class="section">
    <h2>5. UI Element Inventory (Live Inspected Controls)</h2>
    <table>
      <thead><tr><th>Page</th><th>Tag / Role</th><th>Label / Name</th><th>Selector Context</th><th>Parent Container</th><th>State</th></tr></thead>
      <tbody>
        {% for el in report.ui_element_inventory.live_elements[:60] %}
        <tr>
          <td><code>{{ el.page_route }}</code></td>
          <td><code>{{ el.tag }}{% if el.role %} / {{ el.role }}{% endif %}</code></td>
          <td>{{ el.accessible_name or el.text or el.placeholder or '—' }}</td>
          <td><code>{{ el.primary_selector or 'No stable selector' }}</code></td>
          <td>
            {% if el.parent_context %}
              <code>{{ el.parent_context.parent_selector }}</code>
              {% if el.parent_context.parent_heading %}<div class="muted">{{ el.parent_context.parent_heading }}</div>{% endif %}
            {% else %}—{% endif %}
          </td>
          <td>{{ 'Visible' if el.visible else 'Hidden' }} / {{ 'Enabled' if el.enabled else 'Disabled' }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  <!-- 6. Selector Inventory -->
  <div class="section">
    <h2>6. Verified Selector Inventory</h2>
    <table>
      <thead><tr><th>Selector</th><th>Strategy</th><th>Page</th><th>Live Matches</th><th>Unique</th><th>Source Component</th></tr></thead>
      <tbody>
        {% for sel in report.selector_inventory.selectors[:60] %}
        <tr>
          <td><code>{{ sel.selector }}</code></td>
          <td>{{ sel.strategy }}</td>
          <td><code>{{ sel.page_route }}</code></td>
          <td>{{ sel.match_count }}</td>
          <td>{{ 'Unique (1)' if sel.is_unique else 'Ambiguous (' ~ sel.match_count ~ ')' }}</td>
          <td><code>{{ sel.source_component or 'Runtime DOM' }}</code></td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  <!-- 7. Features & Functionality -->
  <div class="section">
    <h2>7. Detected Features &amp; Data Models</h2>
    <ul>
      {% for feat in report.features_and_functionality.features %}
      <li>
        <strong>{{ feat.name }}</strong>
        [<code>{{ feat.status or 'inferred' }}</code> · confidence {{ feat.confidence }}] —
        {{ (feat.evidence or []) | join('; ') or feat.evidence }}
        <details><summary>Feature evidence and workflows</summary>
          <p>{{ feat.description }} {{ (feat.preconditions or [])|join(', ') }}</p>
          <p>Pages {{ feat.related_routes|join(', ') }} · Components {{ feat.related_components|join(', ') }}</p>
          <p>APIs {{ feat.related_apis|join(', ') }} · Models {{ feat.related_db_models|join(', ') }}</p>
          {% for w in feat.workflows %}<p>{{ w.from }} → {{ w.label }} → {{ w.to }}</p>{% endfor %}
          {% for g in feat.gaps %}<p>{{ g }}</p>{% endfor %}
        </details>
      </li>
      {% endfor %}
    </ul>
    {% set db_list = (report.database.models if report.database is defined and report.database.models else report.features_and_functionality.db_models | default([])) %}
    {% if db_list %}
      <h3>Database Models</h3>
      <p>
        {% for m in db_list %}
          <code>{{ m.name }}</code> ({{ m.orm }}){% if not loop.last %}, {% endif %}
        {% endfor %}
      </p>
    {% endif %}
  </div>

  <!-- 8. Analysis Limitations -->
  <div class="section">
    <h2>8. Analysis Limitations, Evidence &amp; Assumptions</h2>
    {% if report.analysis_limitations.static_limitations %}
      <h3>Static Limitations</h3>
      <ul>{% for l in report.analysis_limitations.static_limitations %}<li>{{ l }}</li>{% endfor %}</ul>
    {% endif %}
    {% if report.analysis_limitations.runtime_limitations %}
      <h3>Live Exploration Limitations</h3>
      <ul>{% for l in report.analysis_limitations.runtime_limitations %}<li>{{ l }}</li>{% endfor %}</ul>
    {% endif %}
    {% if report.analysis_limitations.assumptions %}
      <h3>Recorded Assumptions</h3>
      <ul>{% for a in report.analysis_limitations.assumptions %}<li>{{ a }}</li>{% endfor %}</ul>
    {% endif %}
  </div>
<section><h2>Data constraints and relationships</h2>
{% for model in (report.database.models if report.database is defined else []) %}<p><strong>{{ model.name }}</strong> {{ (model.constraints or [])|join(', ') }}
{% for rel in model.relationships %} · {{ rel.field }} → {{ rel.target_model }} {{ rel.constraint or '' }}{% endfor %}</p>{% endfor %}
</section>
{% if report.security_review %}<section><h2>Access policy evidence</h2>
<p>Anonymous browser observation. Role and ownership outcomes require reviewed fixtures.</p>
{% for item in report.security_review.source_observations %}<p>{{ item.method }} {{ item.path }} · {{ item.guard|join(', ') }} · {{ item.ownership_filter or '' }} · {{ item.evidence }}</p>{% endfor %}</section>{% endif %}
{% if report.testing_recommendations %}<section><h2>Prioritized testing opportunities</h2>
    {% for r in report.testing_recommendations %}<p><strong>{{ r.priority }} · {{ r.feature }}</strong>
    {{ r.objective }}. {{ r.expected }} Evidence <code>{{ r.evidence }}</code></p>{% endfor %}</section>{% endif %}
</body>
</html>
"""

_jinja_env = Environment(autoescape=select_autoescape(["html"]))


def render_analysis_html(report_data: Dict[str, Any]) -> str:
    tmpl = _jinja_env.from_string(_PROJECT_REPORT_TEMPLATE)
    return tmpl.render(report=report_data)


def _minimal_pdf_bytes(lines: list[str]) -> bytes:
    """Pure-Python minimal PDF 1.4 fallback when headless Chromium PDF rendering is unavailable."""
    safe_lines = [ln.encode("latin-1", errors="replace").decode("latin-1") for ln in lines[:48]]
    content_cmds = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
    for idx, ln in enumerate(safe_lines):
        escaped = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx == 0:
            content_cmds.append(f"({escaped}) Tj")
        else:
            content_cmds.append(f"T* ({escaped}) Tj")
    content_cmds.append("ET")
    stream_data = "\n".join(content_cmds).encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii") + stream_data + b"\nendstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _render_pdf_via_playwright_sync(html_path: str, pdf_path: str) -> Optional[str]:
    try:
        def _builder(pw_pkg: str, pw_test_pkg: str) -> str:
            return f"""
let pw;
try {{ pw = require({json.dumps(pw_pkg)}); }} catch {{ pw = require({json.dumps(pw_test_pkg)}); }}
(async () => {{
  let browser;
  try {{
    browser = await pw.chromium.launch({{ headless: true }});
    const page = await browser.newPage();
    await page.goto({json.dumps(Path(html_path).resolve().as_uri())}, {{ waitUntil: 'load', timeout: 15000 }});
    await page.pdf({{
      path: {json.dumps(str(Path(pdf_path).resolve()))},
      format: 'A4',
      printBackground: true,
      margin: {{ top: '16mm', right: '14mm', bottom: '16mm', left: '14mm' }}
    }});
    console.log(JSON.stringify({{ ok: true }}));
  }} catch (err) {{
    console.log(JSON.stringify({{ ok: false, error: err && err.message ? err.message : String(err) }}));
  }} finally {{
    if (browser) await browser.close().catch(() => {{}});
  }}
}})();
"""
        res, err = _run_node_playwright_script(_builder, timeout_s=30)
        if res and res.get("ok") and os.path.exists(pdf_path):
            return None
        return (res or {}).get("error") or err or "Playwright PDF generation failed"
    except Exception as exc:
        return str(exc)


async def generate_and_save_analysis_reports(
    project_id: str,
    analysis_id: str,
    report_data: Dict[str, Any],
) -> Dict[str, Optional[str]]:
    """
    Generate JSON, HTML, and PDF analysis reports inside project-scoped artifact storage.
    Returns dict `{ "json": ..., "html": ..., "pdf": ... }`.
    """
    out_dir = Path(settings.ARTIFACT_DIR) / "projects" / project_id / "analysis" / analysis_id
    out_dir.mkdir(parents=True, exist_ok=True)

    json_path = out_dir / "project-analysis-report.json"
    html_path = out_dir / "project-analysis-report.html"
    pdf_path = out_dir / "project-analysis-report.pdf"

    json_path.write_text(json.dumps(report_data, indent=2), encoding="utf-8")
    html_content = render_analysis_html(report_data)
    html_path.write_text(html_content, encoding="utf-8")

    pdf_err = await asyncio.to_thread(
        _render_pdf_via_playwright_sync,
        str(html_path),
        str(pdf_path),
    )
    if pdf_err or not pdf_path.exists():
        log.warning("analysis_report.playwright_pdf_fallback", error=pdf_err)
        ov = report_data.get("overview", {})
        mv = report_data.get("match_validation", {})
        counts = ov.get("counts", {})
        fallback_lines = [
            f"TestSphere Project Analysis Report: {ov.get('project_name', 'Project')}",
            f"Target URL: {ov.get('target_url', '')}",
            f"ZIP Archive: {ov.get('zip_filename', '')}",
            f"Frameworks: {ov.get('framework_summary', 'Unknown')}",
            f"Match Status: {mv.get('match_status', 'unknown')} ({mv.get('confidence', 0)}%)",
            f"Summary: {mv.get('summary', '')}",
            f"Source Files: {counts.get('source_files', 0)} | Static Routes: {counts.get('static_routes', 0)} | Live Pages: {counts.get('live_pages', 0)}",
            f"API Endpoints: {counts.get('api_endpoints', 0)} | Live Elements: {counts.get('live_elements', 0)} | Unique Selectors: {counts.get('unique_selectors', 0)}",
        ]
        for ev in (mv.get("supporting_evidence") or [])[:8]:
            fallback_lines.append(f"+ {ev[:95]}")
        for cf in (mv.get("conflicting_evidence") or [])[:8]:
            fallback_lines.append(f"! CONFLICT: {cf[:90]}")
        pdf_path.write_bytes(_minimal_pdf_bytes(fallback_lines))

    return {
        "json": str(json_path.resolve()),
        "html": str(html_path.resolve()),
        "pdf": str(pdf_path.resolve()) if pdf_path.exists() else None,
    }
