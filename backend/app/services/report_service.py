"""
Report generation service — JUnit XML, JSON, and HTML reports.
"""
import json
from datetime import datetime, timezone
from typing import List, Optional
from pathlib import Path

import structlog
from jinja2 import Environment, BaseLoader

log = structlog.get_logger()

_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>TestSphere Report — {{ run_id }}</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #f8f9fa; color: #212529; margin: 0; padding: 24px; }
    h1 { font-size: 1.5rem; font-weight: 600; margin: 0 0 8px; }
    .meta { color: #6c757d; font-size: 0.875rem; margin-bottom: 24px; }
    .summary { display: flex; gap: 16px; margin-bottom: 24px; flex-wrap: wrap; }
    .stat { background: #fff; border: 1px solid #dee2e6; border-radius: 8px; padding: 16px 24px; min-width: 120px; }
    .stat-value { font-size: 2rem; font-weight: 700; }
    .stat-label { font-size: 0.75rem; color: #6c757d; text-transform: uppercase; letter-spacing: 0.05em; }
    .passed .stat-value { color: #198754; }
    .failed .stat-value { color: #dc3545; }
    .healed .stat-value { color: #fd7e14; }
    table { width: 100%; border-collapse: collapse; background: #fff; border-radius: 8px; overflow: hidden; border: 1px solid #dee2e6; }
    th { background: #f1f3f5; font-weight: 600; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.05em; padding: 10px 16px; text-align: left; }
    td { padding: 10px 16px; border-top: 1px solid #dee2e6; font-size: 0.875rem; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 0.75rem; font-weight: 600; }
    .badge-passed { background: #d1e7dd; color: #0f5132; }
    .badge-failed { background: #f8d7da; color: #842029; }
    .badge-healed { background: #fff3cd; color: #664d03; }
    .badge-skipped { background: #e2e3e5; color: #41464b; }
    .error-msg { color: #dc3545; font-size: 0.8rem; max-width: 400px; white-space: pre-wrap; word-break: break-all; }
    footer { margin-top: 40px; text-align: center; color: #adb5bd; font-size: 0.75rem; }
  </style>
</head>
<body>
  <h1>TestSphere Test Report</h1>
  <div class="meta">Run ID: {{ run_id }} &nbsp;|&nbsp; {{ status }} &nbsp;|&nbsp; {{ started_at }} &nbsp;|&nbsp; Duration: {{ duration }}</div>
  <div class="summary">
    <div class="stat"><div class="stat-value">{{ total_steps }}</div><div class="stat-label">Total Steps</div></div>
    <div class="stat passed"><div class="stat-value">{{ passed_steps }}</div><div class="stat-label">Passed</div></div>
    <div class="stat failed"><div class="stat-value">{{ failed_steps }}</div><div class="stat-label">Failed</div></div>
    <div class="stat healed"><div class="stat-value">{{ healed_steps }}</div><div class="stat-label">Healed</div></div>
  </div>
  <table>
    <thead>
      <tr><th>#</th><th>Step</th><th>Status</th><th>Duration</th><th>Error</th></tr>
    </thead>
    <tbody>
    {% for step in steps %}
      <tr>
        <td>{{ step.order }}</td>
        <td>{{ step.title }}</td>
        <td><span class="badge badge-{{ step.status }}">{{ step.status }}</span></td>
        <td>{{ step.duration }}</td>
        <td><div class="error-msg">{{ step.error or '' }}</div></td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  {% if verification %}<h2>Verification outcomes</h2><dl>{% for k,v in verification.items() %}
    <dt>{{ k|replace('_',' ') }}</dt><dd>{{ v }}</dd>{% endfor %}</dl>{% endif %}
  {% if assessment %}
  <section><h2>Security Assessment</h2><p>{{ assessment.checks_performed }} checks performed against saved evidence.
  {{ assessment.informational_findings }} informational findings. {{ assessment.notice }}</p>
  <p>Intelligence snapshot <code>{{ assessment.analysis_id }}</code>
  {% if assessment.scope %} · {{ assessment.scope.scheme }} · {{ assessment.scope.host }} · port {{ assessment.scope.port }}{% endif %}</p>
  <dl>{% for state,n in assessment.states.items() %}<dt>{{ state }}</dt><dd>{{ n }}</dd>{% endfor %}</dl>
  <h3>Finding severity</h3><p>{% for severity,n in assessment.severity.items() %}{{ severity }} ({{ n }}) {% endfor %}</p>
  <h3>Category results</h3>{% for category,states in assessment.categories.items() %}<p>{{ category }} · {{ states }}</p>{% endfor %}
  <table><thead><tr><th>Finding and scope</th><th>Assessment</th><th>Evidence and follow-up</th></tr></thead><tbody>
  {% for f in assessment.findings %}<tr><td>{{ f.title }}<br>{{ f.category }} · {{ f.id }}<br>{{ f.affected_url }} {{ f.component }}</td>
  <td>{{ f.verification_status }} · {{ f.severity }}<br>{{ f.confidence }} confidence</td>
  <td>{{ f.detection_method }} · {{ f.evidence }}<p>{{ f.potential_impact }} {{ f.recommended_remediation }}</p>
  {% if f.reproduction_steps %}<details><summary>Verify observation</summary><ol>{% for step in f.reproduction_steps %}<li>{{ step }}</li>{% endfor %}</ol></details>{% endif %}</td></tr>{% endfor %}</tbody></table>
  <h3>Testing limitations</h3><ul>{% for reason in assessment.limitations %}<li>{{ reason }}</li>{% endfor %}</ul></section>
  {% endif %}
  {% if strategy %}
  <h2>Approved strategy and coverage</h2>
  <p>{{ strategy.generated }} proposed · {{ strategy.validation }} · {{ strategy.decisions }} · {{ strategy.outcomes }}</p>
  <table><tr><th>Case</th><th>Category / risk</th><th>Result</th><th>Observation or limitation</th></tr>
  {% for c in strategy.cases %}<tr><td>{{ c.id }} · {{ c.objective }}</td><td>{{ c.category }} / {{ c.risk }}</td>
  <td>{{ c.decision }} · {{ c.result }}</td><td>{{ c.expected }}<br>{{ c.validation.reasons|join(' ') }}
  {% if c.diagnosis %}<p>{{ c.diagnosis.root_cause_evidence }} {{ c.diagnosis.potential_impact }}</p>
  <p>Suggested next step · {{ c.diagnosis.proposed_next_step }} Severity · {{ c.diagnosis.defect_severity }}</p>{% endif %}
  <ol>{% for step in c.reproduction %}<li>{{ step }}</li>{% endfor %}</ol></td></tr>{% endfor %}</table>
  <h3>Coverage by category</h3>{% for k,v in strategy.categories.items() %}<p>{{ k }} · {{ v }}</p>{% endfor %}
  <h3>Remaining gaps</h3><ul>{% for g in strategy.gaps %}<li>{{ g }}</li>{% endfor %}</ul>
  <p>{{ strategy.diagnostic_guidance }}</p>
  {% for image in strategy.screenshots %}<p><a href="{{ image }}">{{ image }}</a></p>{% endfor %}{% endif %}
  <footer>Generated by TestSphere &bull; {{ generated_at }}</footer>
</body>
</html>"""


def _ms_to_human(ms: Optional[int]) -> str:
    if ms is None:
        return "—"
    if ms < 1000:
        return f"{ms}ms"
    return f"{ms / 1000:.1f}s"


def generate_json_report(run_data: dict) -> str:
    """Serialize a run to JSON."""
    return json.dumps(run_data, indent=2, default=str)


def generate_html_report(run_data: dict) -> str:
    """Render an HTML report from run data dict."""
    env = Environment(loader=BaseLoader(), autoescape=True)
    template = env.from_string(_HTML_TEMPLATE)

    steps = []
    for sr in run_data.get("step_results", []):
        steps.append({
            "order": sr.get("order", ""),
            "title": sr.get("title", ""),
            "status": sr.get("status", ""),
            "duration": _ms_to_human(sr.get("duration_ms")),
            "error": sr.get("error_message", "") or "",
        })

    started = run_data.get("started_at")
    if isinstance(started, datetime):
        started_str = started.strftime("%Y-%m-%d %H:%M:%S UTC")
    else:
        started_str = str(started or "—")

    return template.render(
        run_id=run_data.get("id", ""),
        status=run_data.get("status", "").upper(),
        started_at=started_str,
        duration=_ms_to_human(run_data.get("duration_ms")),
        total_steps=run_data.get("total_steps", 0),
        passed_steps=run_data.get("passed_steps", 0),
        failed_steps=run_data.get("failed_steps", 0),
        healed_steps=run_data.get("healed_steps", 0),
        steps=steps,
        verification=run_data.get("verification"),
        strategy=run_data.get("strategy"),
        assessment=run_data.get("security_assessment"),
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    )


def generate_junit_report(run_data: dict) -> str:
    """Generate a JUnit XML report."""
    try:
        from junitparser import JUnitXml, TestSuite, TestCase, Failure, Skipped
        suite = TestSuite(run_data.get("id", "run"))
        suite.timestamp = str(run_data.get("started_at", ""))

        for sr in run_data.get("step_results", []):
            case = TestCase(name=sr.get("title", "step"), classname="TestSphere")
            dur = sr.get("duration_ms")
            if dur is not None:
                case.time = dur / 1000

            status = sr.get("status", "")
            if status == "failed":
                f = Failure(sr.get("error_message", "Step failed"))
                case.result = [f]
            elif status == "skipped":
                case.result = [Skipped()]

            suite.add_testcase(case)

        xml = JUnitXml()
        xml.add_testsuite(suite)
        return xml.tostring().decode()
    except ImportError:
        log.warning("report_service.junitparser_unavailable")
        return f'<?xml version="1.0"?><testsuites><testsuite name="{run_data.get("id", "run")}" tests="{run_data.get("total_steps", 0)}" failures="{run_data.get("failed_steps", 0)}"/></testsuites>'


async def save_reports(run_data: dict, artifact_dir: str, run_id: str) -> dict:
    """Generate and save all report formats. Returns paths."""
    base = Path(artifact_dir) / run_id
    base.mkdir(parents=True, exist_ok=True)

    paths = {}
    try:
        html = generate_html_report(run_data)
        html_path = base / "report.html"
        html_path.write_text(html, encoding="utf-8")
        paths["html"] = str(html_path)
    except Exception as e:
        log.error("report_service.html_failed", error=str(e))

    try:
        junit = generate_junit_report(run_data)
        junit_path = base / "report.xml"
        junit_path.write_text(junit, encoding="utf-8")
        paths["junit"] = str(junit_path)
    except Exception as e:
        log.error("report_service.junit_failed", error=str(e))

    try:
        js = generate_json_report(run_data)
        json_path = base / "report.json"
        json_path.write_text(js, encoding="utf-8")
        paths["json"] = str(json_path)
    except Exception as e:
        log.error("report_service.json_failed", error=str(e))

    return paths
