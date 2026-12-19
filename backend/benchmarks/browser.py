"""Run hand-authored steps through the actual TestSphere template and journal reader."""
import json
import os
import shutil
import subprocess
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from app.models import StepResult, StepStatus
from app.services.result_mapper import read_step_journal
from app.services.test_generator import generate_playwright_test

BACKEND = Path(__file__).resolve().parents[1]
VARIANTS = ("original", "cosmetic", "wrong", "negated", "renamed", "removed")


def page_url(app, variant):
    flow = app["workflow"]
    expected = flow["expected"]
    result = {"wrong": flow["wrong"], "negated": "Not true: " + expected}.get(variant, expected)
    html = ["<!doctype html><meta charset=utf-8><output id='result'></output>"]
    if variant == "cosmetic":
        html.append("<style>button {padding: 8px; color: navy}</style><header>Updated today</header>")
    for key, label in app["buttons"].items():
        target = key == flow["button"]
        if target and variant == "removed":
            continue
        button_id = key + "-v2" if target and variant == "renamed" else key
        value = result if target else "Unrelated action"
        html.append(f'<button id="{escape(button_id)}" data-value="{escape(value)}">{escape(label)}</button>')
    html.append("""<script>
        document.addEventListener('click', e => {
          document.querySelector('output').textContent = e.target.dataset.value;
        });
    </script>""")
    return "data:text/html;charset=utf-8," + quote("".join(html), safe="")


def scenarios(apps):
    steps, cases = [], []
    for app in apps:
        flow = app["workflow"]
        for variant in VARIANTS:
            start = len(steps) + 1
            case = app["id"] + "-" + variant
            cases.append((app["id"], variant, start))
            actions = [
                ("navigate", {"value": page_url(app, variant), "timeout_ms": 5000}),
                ("click", {"selector": "#" + flow["button"]}),
                ("assert_text", {"selector": "#result", "assertion": flow["expected"]}),
            ]
            for action, params in actions:
                steps.append({"test_case_id": case, "order": len(steps) + 1,
                              "title": action, "action_type": action, "timeout_ms": 800, **params})
    return steps, cases


def classify(variant, statuses):
    if statuses == ["passed", "passed", "passed"]:
        if variant in ("wrong", "negated", "removed"):
            return "false_pass"
        return "recovered" if variant == "renamed" else "clean_pass"
    if statuses == ["passed", "passed", "failed"] and variant in ("wrong", "negated"):
        return "defect_detected"
    if statuses == ["passed", "failed", "skipped"] and variant in ("renamed", "removed"):
        return "locator_break" if variant == "renamed" else "missing_control_detected"
    raise RuntimeError(f"Unexpected execution for {variant}: {statuses}. Inspect the runner before scoring.")


def run_browser(apps):
    steps, cases = scenarios(apps)
    code = generate_playwright_test("TestSphere baseline", steps)
    node = shutil.which("node")
    cli = BACKEND / "node_modules/@playwright/test/cli.js"
    if not node or not cli.exists():
        raise RuntimeError("Install Node and backend dependencies with npm ci before --browser")
    env = os.environ.copy()
    cache = Path.home() / "AppData/Local/ms-playwright"
    if os.name == "nt" and cache.exists():
        env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache))
    # Inside backend for Node module resolution. All files are disposable.
    with TemporaryDirectory(dir=BACKEND, prefix="ts_bench_") as tmp:
        work = Path(tmp)
        journal = work / "steps.jsonl"
        env["TESTSPHERE_STEP_LOG"] = str(journal)
        (work / "baseline.spec.js").write_text(code, encoding="utf-8")
        proc = subprocess.run(
            [node, str(cli), "test", "--workers=1", "--retries=0", "--reporter=json"],
            cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        try:
            report = json.loads(proc.stdout)
        except ValueError as exc:
            raise RuntimeError(f"Missing Playwright report: {proc.stderr[-800:]}") from exc
        stats = report.get("stats", {})
        if (report.get("errors") or stats.get("expected", 0) + stats.get("unexpected", 0) != len(cases)
                or proc.returncode != int(bool(stats.get("unexpected")))):
            raise RuntimeError(f"Incomplete Playwright run: {stats} {proc.stderr[-800:]}")
        rows = {s["order"]: StepResult(order=s["order"], status=StepStatus.PENDING) for s in steps}
        read_step_journal(journal, rows)
        if not journal.exists() or any(row.status in (StepStatus.PENDING, StepStatus.RUNNING) for row in rows.values()):
            raise RuntimeError(f"Incomplete step journal. Check Chromium installation. {proc.stdout[:1200]}")
        results = []
        for app, variant, start in cases:
            group = [rows[i] for i in range(start, start + 3)]
            statuses = [row.status.value for row in group]
            outcome = classify(variant, statuses)
            failure = next((row for row in group if row.status == StepStatus.FAILED), None)
            results.append(dict(app=app, variant=variant, statuses=statuses, outcome=outcome,
                                failure_kind=failure.failure_kind.value if failure else None))
        if stats["unexpected"] != sum("failed" in row["statuses"] for row in results):
            raise RuntimeError("Reporter and step journal disagree about failed cases")
        return results
