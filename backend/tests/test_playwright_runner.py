import os
import shutil
import tempfile
import subprocess
from pathlib import Path
import pytest

from app.workers.tasks import _resolve_playwright_runner, _check_playwright_browsers


def test_resolve_playwright_runner_success():
    """Verify that Node and @playwright/test can be located."""
    node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()

    assert node_exe is not None
    assert Path(node_exe).exists()
    assert Path(cli_path).exists()
    assert Path(cli_path).name == "cli.js"
    assert Path(node_modules_dir).exists()
    assert (Path(node_modules_dir) / "@playwright" / "test").exists()


def test_resolve_playwright_runner_missing_node(monkeypatch):
    """Verify informative error if Node is not found in PATH."""
    monkeypatch.setattr(shutil, "which", lambda cmd: None if cmd == "node" else "/usr/bin/something")
    with pytest.raises(RuntimeError, match="Node.js executable was not found"):
        _resolve_playwright_runner()


def test_check_playwright_browsers():
    """Verify detection of installed browser binaries."""
    has_chromium = _check_playwright_browsers("chromium")
    # Chromium was confirmed installed in %LOCALAPPDATA%\ms-playwright
    assert has_chromium is True


def test_playwright_runner_execution_and_cleanup():
    """
    Verify that an isolated generated Playwright test runs successfully,
    captures results.json, and cleans up temporary resources.
    """
    node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()

    tmp_dir = tempfile.mkdtemp(prefix="ts_verify_run_")
    artifact_dir = tempfile.mkdtemp(prefix="ts_verify_artifact_")
    screenshot_dir = os.path.join(artifact_dir, "screenshots")
    os.makedirs(screenshot_dir, exist_ok=True)

    try:
        pw_config = os.path.join(tmp_dir, "playwright.config.js")
        with open(pw_config, "w", encoding="utf-8") as f:
            f.write("""
const { defineConfig } = require('@playwright/test');
module.exports = defineConfig({
  testDir: '.',
  timeout: 30000,
  use: { headless: true },
  reporter: [['json', { outputFile: 'results.json' }]],
});
""")

        test_file = os.path.join(tmp_dir, "test.spec.js")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("""
const { test, expect } = require('@playwright/test');
test('e2e runner verification', async ({ page }) => {
  await page.setContent('<div id="status">OK</div>');
  await expect(page.locator('#status')).toHaveText('OK');
  await page.screenshot({ path: 'screenshots/step-1.png' });
});
""")

        proc_env = {
            **os.environ,
            "NODE_PATH": node_modules_dir,
            "CI": "1",
            "PLAYWRIGHT_JSON_OUTPUT_NAME": "results.json",
        }
        if "PLAYWRIGHT_BROWSERS_PATH" in proc_env and proc_env["PLAYWRIGHT_BROWSERS_PATH"] == "0":
            del proc_env["PLAYWRIGHT_BROWSERS_PATH"]

        proc = subprocess.run(
            [
                node_exe,
                cli_path,
                "test",
                "--config", "playwright.config.js",
                "--output", screenshot_dir,
                "test.spec.js",
            ],
            capture_output=True,
            text=True,
            cwd=tmp_dir,
            timeout=30,
            env=proc_env,
        )

        assert proc.returncode == 0, f"Playwright failed (code {proc.returncode}): {proc.stderr}"

        # Verify results.json exists and contains passing test
        results_path = os.path.join(tmp_dir, "results.json")
        assert os.path.exists(results_path)

        import json
        with open(results_path, encoding="utf-8") as rf:
            results_data = json.load(rf)

        assert results_data["stats"]["expected"] == 1
        assert results_data["stats"]["unexpected"] == 0

        # Verify screenshot copy logic
        tmp_screenshots = os.path.join(tmp_dir, "screenshots")
        assert os.path.exists(tmp_screenshots)
        for img_file in os.listdir(tmp_screenshots):
            if img_file.endswith(".png"):
                shutil.copy2(os.path.join(tmp_screenshots, img_file), os.path.join(screenshot_dir, img_file))

        assert os.path.exists(os.path.join(screenshot_dir, "step-1.png"))

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        shutil.rmtree(artifact_dir, ignore_errors=True)

    # Verify temp dir cleanup
    assert not os.path.exists(tmp_dir)
    assert not os.path.exists(artifact_dir)


def test_concurrent_playwright_runs():
    """Verify that multiple concurrent runs execute in isolated directories without collision."""
    from concurrent.futures import ThreadPoolExecutor

    node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()

    def _single_run(name: str):
        tmp_dir = tempfile.mkdtemp(prefix=f"ts_concurrent_{name}_")
        try:
            pw_config = os.path.join(tmp_dir, "playwright.config.js")
            with open(pw_config, "w", encoding="utf-8") as f:
                f.write("""
const { defineConfig } = require('@playwright/test');
module.exports = defineConfig({
  testDir: '.',
  timeout: 30000,
  use: { headless: true },
  reporter: [['json', { outputFile: 'results.json' }]],
});
""")
            test_file = os.path.join(tmp_dir, "test.spec.js")
            with open(test_file, "w", encoding="utf-8") as f:
                f.write(f"""
const {{ test, expect }} = require('@playwright/test');
test('concurrent {name}', async ({{ page }}) => {{
  await page.setContent('<div>{name}</div>');
  await expect(page.locator('div')).toHaveText('{name}');
}});
""")
            proc_env = {
                **os.environ,
                "NODE_PATH": node_modules_dir,
                "CI": "1",
                "PLAYWRIGHT_JSON_OUTPUT_NAME": "results.json",
            }
            if "PLAYWRIGHT_BROWSERS_PATH" in proc_env and proc_env["PLAYWRIGHT_BROWSERS_PATH"] == "0":
                del proc_env["PLAYWRIGHT_BROWSERS_PATH"]

            proc = subprocess.run(
                [node_exe, cli_path, "test", "--config", "playwright.config.js", "test.spec.js"],
                capture_output=True,
                text=True,
                cwd=tmp_dir,
                timeout=30,
                env=proc_env,
            )
            results_path = os.path.join(tmp_dir, "results.json")
            return proc.returncode, os.path.exists(results_path)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    with ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(_single_run, "run_alpha")
        f2 = executor.submit(_single_run, "run_beta")
        code1, has1 = f1.result()
        code2, has2 = f2.result()

    assert code1 == 0 and has1 is True
    assert code2 == 0 and has2 is True


def test_resolve_execution_url_windows_and_docker(monkeypatch):
    """Verify environment-aware URL resolution for Windows host vs Docker container."""
    from app.services.playwright_connectivity import resolve_execution_url

    # Inside Docker: localhost / 127.0.0.1 -> host.docker.internal
    assert resolve_execution_url("http://localhost:5175", in_docker=True) == "http://host.docker.internal:5175"
    assert resolve_execution_url("http://127.0.0.1:3001/login", in_docker=True) == "http://host.docker.internal:3001/login"
    assert resolve_execution_url("https://example.com", in_docker=True) == "https://example.com"

    # On Windows host: localhost stays localhost
    assert resolve_execution_url("http://localhost:5175", in_docker=False) == "http://localhost:5175"

    # On Windows host when host.docker.internal doesn't resolve -> falls back to localhost
    import app.services.playwright_connectivity as pc
    monkeypatch.setattr(pc, "_can_resolve_host", lambda h: False)
    assert resolve_execution_url("http://host.docker.internal:5175/app", in_docker=False) == "http://localhost:5175/app"


def test_check_target_reachable_via_playwright_unreachable():
    """Verify Playwright connectivity check detects an unreachable local port."""
    from app.services.playwright_connectivity import check_target_reachable_via_playwright

    # Pick an unused ephemeral port
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        unused_port = s.getsockname()[1]

    res = check_target_reachable_via_playwright(f"http://localhost:{unused_port}", timeout_ms=5000)
    assert res.reachable is False
    assert res.error is not None
    assert "unreachable" in res.error.lower() or "err_" in res.error.lower()


def test_check_target_reachable_via_playwright_localhost_success():
    """Verify Playwright connectivity probe succeeds against a live localhost HTTP server."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from app.services.playwright_connectivity import check_target_reachable_via_playwright

    body = b"<!doctype html><html><title>Local Target</title><body>OK</body></html>"

    class OkHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), OkHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        res = check_target_reachable_via_playwright(f"http://localhost:{srv.server_address[1]}", timeout_ms=5000)
        assert res.reachable is True
        assert res.http_status == 200
        assert res.page_title == "Local Target"
    finally:
        srv.shutdown()
        srv.server_close()


def test_browser_launch_failure_and_navigation_timeout_mapping():
    """Verify browser executable failure and real Playwright navigation timeout map accurately."""
    import time
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from app.models import StepResult, StepStatus, RunStatus, FailureKind
    from app.services.result_mapper import map_playwright_results
    from app.services.test_generator import generate_playwright_test

    # 1. Browser launch failure mapping
    step_results = [
        StepResult(id="s1", run_id="r1", order=1, title="Navigate", status=StepStatus.PENDING),
        StepResult(id="s2", run_id="r1", order=2, title="Verify", status=StepStatus.PENDING),
    ]
    summary = map_playwright_results(
        step_results,
        pw_results=None,
        proc_returncode=1,
        proc_stderr="browserType.launch: Executable doesn't exist at C:\\ms-playwright\\chromium",
    )
    assert summary.run_status == RunStatus.ERROR
    assert step_results[0].status == StepStatus.SKIPPED
    assert "browser binary missing" in step_results[0].logs[0]
    assert step_results[1].status == StepStatus.SKIPPED

    # 2. Real navigation timeout against slow localhost server
    class SlowHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(2.0)
            try:
                self.send_response(200)
                self.end_headers()
            except Exception:
                pass

        def log_message(self, fmt, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()
    tmp_dir = tempfile.mkdtemp(prefix="ts_nav_to_")
    try:
        slow_url = f"http://localhost:{srv.server_address[1]}/"
        steps_def = [{"order": 1, "title": "Slow navigate", "action_type": "navigate", "value": slow_url, "timeout_ms": 400}]
        code = generate_playwright_test("Nav Timeout", steps_def, total_timeout_ms=10000)
        with open(os.path.join(tmp_dir, "playwright.config.js"), "w", encoding="utf-8") as f:
            f.write("const { defineConfig } = require('@playwright/test'); module.exports = defineConfig({ testDir: '.', timeout: 10000, use: { headless: true }, reporter: [['json', { outputFile: 'results.json' }]] });")
        with open(os.path.join(tmp_dir, "test.spec.js"), "w", encoding="utf-8") as f:
            f.write(code)
        env = {**os.environ, "NODE_PATH": node_modules_dir, "CI": "1"}
        if env.get("PLAYWRIGHT_BROWSERS_PATH") == "0":
            del env["PLAYWRIGHT_BROWSERS_PATH"]
        proc = subprocess.run([node_exe, cli_path, "test", "--config", "playwright.config.js", "test.spec.js"], cwd=tmp_dir, capture_output=True, text=True, env=env)
        import json
        pw_res = json.load(open(os.path.join(tmp_dir, "results.json"), encoding="utf-8"))
        nav_srs = [StepResult(id="n1", run_id="r-nav", order=1, title="Slow navigate", status=StepStatus.PENDING)]
        nav_sum = map_playwright_results(nav_srs, pw_res, proc.returncode, proc.stderr, proc.stdout)
        assert nav_sum.run_status == RunStatus.FAILED
        assert nav_srs[0].status == StepStatus.FAILED
        assert nav_srs[0].failure_kind == FailureKind.TIMEOUT
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_compute_suite_timeout_and_global_interruption_mapping():
    """Verify multi-scenario timeout scaling and global suite interruption mapping."""
    from app.workers.tasks import compute_suite_timeout_seconds
    from app.models import StepResult, StepStatus, RunStatus, FailureKind
    from app.services.result_mapper import map_playwright_results

    assert compute_suite_timeout_seconds(120, 1) == (120, 140)
    assert compute_suite_timeout_seconds(120, 55) == (600, 620)
    assert compute_suite_timeout_seconds(10, 5) == (10, 15)

    # Multi-scenario global timeout: TC-001 passed, TC-002 timed out mid-run, TC-003 skipped
    srs = [
        StepResult(id="s1", run_id="r", order=1, title="Home", status=StepStatus.PENDING),
        StepResult(id="s2", run_id="r", order=2, title="Cat", status=StepStatus.PENDING),
        StepResult(id="s3", run_id="r", order=3, title="Search", status=StepStatus.PENDING),
    ]
    srs[1].status = StepStatus.RUNNING  # Journal captured the start of the interrupted operation.
    scen_map = {1: "TC-001: Home", 2: "TC-002: Category", 3: "TC-003: Search"}
    pw_results = {
        "suites": [{
            "specs": [
                {"title": "TC-001: Home", "tests": [{"results": [{"status": "passed", "duration": 200, "steps": [{"title": "Step 1: Home", "duration": 200}]}]}]},
                {"title": "TC-002: Category", "tests": [{"results": [{"status": "timedOut", "duration": 1000, "error": {"message": "Global timeout"}, "steps": []}]}]},
            ]
        }]
    }
    summary = map_playwright_results(srs, pw_results, proc_returncode=1, step_scenario_map=scen_map)
    assert summary.run_status == RunStatus.FAILED
    assert summary.passed_count == 1
    assert summary.failed_count == 1
    assert summary.skipped_count == 1
    assert srs[0].status == StepStatus.PASSED
    assert srs[1].status == StepStatus.FAILED
    assert srs[1].failure_kind == FailureKind.TIMEOUT
    assert srs[2].status == StepStatus.SKIPPED
    assert srs[2].logs and "timeout" in srs[2].logs[0].lower()


@pytest.mark.asyncio
async def test_execute_run_timeout_persists_error_status_and_skip_reasons(tmp_path, monkeypatch):
    """Kill a real sleeping driver after a confirmed pass, before any final JSON report."""
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from app.database import Base
    from app.models import User, Project, TestPlan, TestStep, TestRun, RunStatus, StepStatus
    from app.config import settings
    from app.workers import tasks

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr(tasks, "_broadcast", lambda *a, **kw: _noop_async())
    monkeypatch.setattr(settings, "ARTIFACT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "TEST_TIMEOUT_SECONDS", 1)

    async def _noop_async():
        return None

    async with SessionLocal() as db:
        u = User(email="t@e.com", username="tuser", hashed_password="x", is_active=True)
        db.add(u)
        await db.flush()
        p = Project(owner_id=u.id, name="Proj", project_type="url", target_url="")
        db.add(p)
        await db.flush()
        plan = TestPlan(project_id=p.id, name="Timeout Plan", requirements="req")
        db.add(plan)
        await db.flush()
        db.add_all([
            TestStep(plan_id=plan.id, order=1, title="Step 1", action_type="navigate", value="http://localhost:5175"),
            TestStep(plan_id=plan.id, order=2, title="Step 2", action_type="click", selector="#btn"),
        ])
        run = TestRun(project_id=p.id, test_plan_id=plan.id, browser="chromium", total_steps=2, status=RunStatus.QUEUED)
        db.add(run)
        await db.commit()
        run_id = run.id

    import app.database as app_db
    monkeypatch.setattr(app_db, "AsyncSessionLocal", SessionLocal)
    import shutil
    driver = tmp_path / "sleeping-runner.js"
    driver.write_text(
        "const fs = require('fs'); const file = process.env.TESTSPHERE_STEP_LOG;"
        "for (const status of ['running','passed']) fs.appendFileSync(file, "
        "JSON.stringify({order:1,status,time:Date.now()}) + '\\n');"
        "setTimeout(() => {}, 60000);", encoding="utf8",
    )
    monkeypatch.setattr(tasks, "_resolve_playwright_runner", lambda: (shutil.which("node"), str(driver), ""))
    monkeypatch.setattr(tasks, "_check_playwright_browsers", lambda b: True)

    await tasks._execute_run(run_id, "celery-test-id")

    async with SessionLocal() as db:
        res = await db.execute(select(TestRun).options(selectinload(TestRun.step_results)).where(TestRun.id == run_id))
        saved_run = res.scalar_one()
        assert saved_run.status == RunStatus.ERROR
        assert "timed out after 6s" in saved_run.error_message.lower()
        assert saved_run.failed_steps == 0
        assert saved_run.passed_steps == 1
        srs = sorted(saved_run.step_results, key=lambda x: x.order)
        assert srs[0].status == StepStatus.PASSED
        assert srs[1].status == StepStatus.SKIPPED
        assert srs[1].logs and "timed out" in srs[1].logs[0].lower()

    await engine.dispose()
