"""
Celery background tasks for TestSphere.

Main task: run_test_plan
- Loads the test run and plan from the database
- Generates Playwright test code
- Executes each step via the async execution service
- Updates step results and overall run status in real time
- Broadcasts progress over WebSockets via Redis pub/sub
- Generates reports and saves artifacts on completion
"""
import asyncio
import json
import time
from pathlib import Path
from app.services.playwright_process import playwright_process
from app.services.result_mapper import finalize_interrupted_run, map_playwright_results, read_step_journal
from datetime import datetime, timezone
from typing import Optional

import structlog
from celery import Task

from app.workers.celery_app import celery_app
from app.config import settings
from app.services.playwright_connectivity import (
    resolve_playwright_runner as _resolve_playwright_runner,
    resolve_execution_url,
    check_target_reachable_via_playwright,
    get_execution_environment,
)

log = structlog.get_logger()


# ---------------------------------------------------------------------------
# Helper: run async code in a Celery (sync) task
# ---------------------------------------------------------------------------

def _run_async(coro):
    """Run an async coroutine in a new event loop (for Celery tasks)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# WebSocket broadcast helper (via Redis pub/sub)
# ---------------------------------------------------------------------------

async def _broadcast(run_id: str, event: dict):
    """Publish a run status event to Redis for WebSocket consumers."""
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)
        await r.publish(f"run:{run_id}", json.dumps(event, default=str))
        await r.aclose()
    except Exception as exc:
        log.warning("tasks.broadcast_failed", run_id=run_id, error=str(exc))


# ---------------------------------------------------------------------------
# Runner environment helpers
# ---------------------------------------------------------------------------


def _check_playwright_browsers(browser_name: str = "chromium") -> bool:
    """Check if Playwright browser binaries appear to be installed."""
    import os
    from pathlib import Path

    custom_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if custom_path and custom_path != "0":
        search_dirs = [Path(custom_path)]
    else:
        search_dirs = []
        if os.name == "nt":
            local_app_data = os.environ.get("LOCALAPPDATA")
            if local_app_data:
                search_dirs.append(Path(local_app_data) / "ms-playwright")
        else:
            home = Path.home()
            search_dirs.append(home / ".cache" / "ms-playwright")
            search_dirs.append(home / "Library" / "Caches" / "ms-playwright")

    prefix = (browser_name or "chromium").lower().split("-")[0]
    for base in search_dirs:
        if base.exists() and base.is_dir():
            matches = list(base.glob(f"{prefix}-*"))
            if matches:
                return True
    return False


# ---------------------------------------------------------------------------
# Main execution logic
# ---------------------------------------------------------------------------

def compute_suite_timeout_seconds(
    base_timeout_s: int,
    scenario_count: int,
    operation_budget_s: int = 0,
) -> tuple[int, int]:
    """
    Compute (playwright_global_timeout_s, subprocess_timeout_s).
    For tight explicit timeouts (< 30s), preserve the exact ceiling; for normal
    runs (>= 30s), scale suite capacity by scenario count up to 600s so multi-scenario
    plans complete and write results.json instead of being killed prematurely.
    """
    base = max(1, int(base_timeout_s or 120))
    if base < 30:
        return base, base + 5
    scenario_budget = max(1, scenario_count) * 25 + 30
    suite_s = max(base, min(600, max(scenario_budget, operation_budget_s + 20)))
    return suite_s, suite_s + 20


async def _save_run_reports(db, run_id, run_dict):
    import os
    from app.models import Artifact, ArtifactKind
    from app.services.report_service import save_reports
    report_paths = await save_reports(run_dict, os.path.abspath(settings.ARTIFACT_DIR), run_id)

    if "security_assessment" in run_dict and not {"json", "html"}.issubset(report_paths):
        raise RuntimeError("The required security assessment reports could not be written.")
    for kind_key, path in report_paths.items():
        kind_map = {"html": ArtifactKind.REPORT_HTML, "junit": ArtifactKind.REPORT_JUNIT, "json": ArtifactKind.REPORT_JSON}
        mime_map = {"html": "text/html", "junit": "application/xml", "json": "application/json"}
        if kind_key in kind_map and os.path.exists(path):
            abs_report_path = os.path.abspath(path)
            art = Artifact(
                run_id=run_id,
                kind=kind_map[kind_key],
                filename=os.path.basename(abs_report_path),
                stored_path=abs_report_path,
                file_size=os.path.getsize(abs_report_path),
                mime_type=mime_map[kind_key],
            )
            db.add(art)



async def _execute_claimed_run(run_id: str, task_id: str, target_verified: bool):
    """Core async logic for executing a test run."""
    from sqlalchemy import select, update
    from sqlalchemy.orm import selectinload
    from app.database import AsyncSessionLocal
    from app.models import TestRun, TestPlan, StepResult, Artifact, RunStatus, StepStatus, ArtifactKind
    from app.services.test_generator import (
        generate_playwright_test,
        extract_step_scenario_mapping,
        group_steps_by_scenario,
    )
    from app.api.test_plans import _load_plan_metadata, approved_strategy
    import os, tempfile, subprocess, shutil

    async with AsyncSessionLocal() as db:
        # Load run with plan and steps
        result = await db.execute(
            select(TestRun)
            .options(
                selectinload(TestRun.test_plan).selectinload(TestPlan.steps),
                selectinload(TestRun.project),
            )
            .where(TestRun.id == run_id)
        )
        run = result.scalar_one_or_none()
        if not run or run.status != RunStatus.QUEUED:
            log.error("tasks.run_not_found", run_id=run_id)
            return

        started = datetime.now(timezone.utc)
        claim = await db.execute(
            update(TestRun).where(TestRun.id == run_id, TestRun.status == RunStatus.QUEUED)
            .values(status=RunStatus.RUNNING, started_at=started, celery_task_id=task_id)
        )
        if claim.rowcount != 1:
            return
        plan = run.test_plan
        steps = sorted(plan.steps, key=lambda step: step.order) if plan else []
        run.total_steps = len(steps)
        step_results = [
            StepResult(run_id=run_id, order=step.order, title=step.title, status=StepStatus.PENDING)
            for step in steps
        ]
        db.add_all(step_results)
        await db.commit()
        await _broadcast(run_id, {"type": "run.started", "run_id": run_id, "status": "running"})
        from app.models import SecurityAssessment, ProjectAnalysis
        assessment = await db.get(SecurityAssessment, run_id)
        security_result = None
        if assessment:
            from app.security.engine import assess, summarize
            snapshot = await db.get(ProjectAnalysis, assessment.analysis_id)
            if not snapshot or snapshot.project_id != run.project_id or snapshot.target_url != run.project.target_url:
                raise RuntimeError("Security evidence no longer matches the project's approved scope.")
            results = {}
            for category in assessment.categories:
                await db.refresh(run, ["status"])
                if run.status == RunStatus.CANCELLED:
                    return
                results[category] = await asyncio.to_thread(assess, category, snapshot.analysis_data,
                                                           snapshot.target_url, settings.SECURITY_ADVISORY_DB)
                assessment.completed = len(results)
                await db.commit()
                await _broadcast(run_id, {"type": "security.progress", "category": category,
                                          "completed": len(results), "total": len(assessment.categories)})
            from app.security.engine import origin
            scope = origin(snapshot.target_url)
            security_result = {**summarize(results), "analysis_id": snapshot.id,
                               "scope": {"scheme": scope[0], "host": scope[1], "port": scope[2]} if scope else None}
            security_result["analyzed_at"] = snapshot.created_at.isoformat()
            assessment.result = security_result
            await db.commit()
            await db.refresh(run, ["status"])
            if run.status == RunStatus.CANCELLED:
                return
            if not plan:
                finished = datetime.now(timezone.utc)
                duration = int((finished-started).total_seconds()*1000)
                await _save_run_reports(db, run_id, dict(id=run_id, status="completed", started_at=started,
                    duration_ms=duration, step_results=[], security_assessment=security_result))
                await db.execute(update(TestRun).where(TestRun.id==run_id, TestRun.status==RunStatus.RUNNING)
                                 .values(status=RunStatus.PASSED,finished_at=finished,duration_ms=duration))
                await db.commit()
                await db.refresh(run, ["status"])
                await _broadcast(run_id, {"type":"run.finished","run_id":run_id,"status":run.status.value})
                return
        if not plan:
            raise RuntimeError("No test plan attached to this run")
        node_exe, cli_path, node_modules_dir = _resolve_playwright_runner()
        browser_to_run = run.browser or settings.PLAYWRIGHT_BROWSER or "chromium"
        if not _check_playwright_browsers(browser_to_run):
            log.warning("tasks.browser_not_detected_in_cache", browser=browser_to_run)

        raw_target_url = run.project.target_url or ""
        target_url = resolve_execution_url(raw_target_url) if raw_target_url else ""
        exec_env = get_execution_environment()
        log.info(
            "tasks.target_url_resolved",
            run_id=run_id,
            execution_env=exec_env,
            original_url=raw_target_url,
            resolved_url=target_url,
        )

        # Pre-execution Playwright connectivity verification in the worker environment
        plan_metadata = _load_plan_metadata(plan.id)
        strategy = approved_strategy(plan, raw_target_url, plan_metadata)
        if target_url and not target_verified and not strategy:
            probe = await asyncio.to_thread(
                check_target_reachable_via_playwright,
                raw_target_url,
                browser_to_run,
            )
            if not probe.reachable:
                log.error(
                    "tasks.target_unreachable",
                    run_id=run_id,
                    execution_env=probe.execution_env,
                    resolved_url=probe.resolved_url,
                    error=probe.error,
                )
                raise RuntimeError(probe.error or f"Target URL '{target_url}' is unreachable")

        def _resolve_step_nav_value(step_val: Optional[str]) -> Optional[str]:
            if not step_val or (
                target_url and step_val == "http://localhost:3000" and raw_target_url != "http://localhost:3000"
            ):
                return target_url or step_val
            if step_val.startswith("http://") or step_val.startswith("https://"):
                return resolve_execution_url(step_val)
            return step_val

        scenario_meta = extract_step_scenario_mapping(plan_metadata)

        step_dicts = [
            {
                "order": s.order,
                "title": s.title,
                "description": s.description,
                "action_type": s.action_type,
                "selector": s.selector,
                "value": (
                    _resolve_step_nav_value(s.value)
                    if s.action_type == "navigate"
                    else s.value
                ),
                "assertion": s.assertion,
                "timeout_ms": s.timeout_ms,
                "retry_count": s.retry_count,
                "is_sensitive": s.is_sensitive,
                "test_case_id": scenario_meta.get(s.order, {}).get("id"),
                "test_case_name": scenario_meta.get(s.order, {}).get("name"),
            }
            for s in steps
        ]

        try:
            scenarios = group_steps_by_scenario(
                plan.name,
                step_dicts,
                default_start_url=target_url or None,
            )
            operation_budget_s = sum(
                min(s.timeout_ms or 30000, settings.PLAYWRIGHT_NAVIGATION_TIMEOUT_MS
                    if s.action_type == "navigate" else settings.PLAYWRIGHT_ACTION_TIMEOUT_MS)
                for s in steps
            ) // 1000
            suite_timeout_s, subprocess_timeout_s = compute_suite_timeout_seconds(
                settings.TEST_TIMEOUT_SECONDS, len(scenarios), operation_budget_s,
            )
            test_code = generate_playwright_test(
                plan_name=plan.name,
                steps=step_dicts,
                total_timeout_ms=settings.TEST_TIMEOUT_SECONDS * 1000,
                approved_routes=strategy['routes'] if strategy else None,
                step_routes=strategy.get('step_routes') if strategy else None,
                default_start_url=target_url or None,
            )
        except Exception as exc:
            raise RuntimeError(f"Test generation failed: {exc}") from exc

        tmp_dir = tempfile.mkdtemp(prefix="ts_run_")
        artifact_run_dir = os.path.abspath(os.path.join(settings.ARTIFACT_DIR, run_id))
        os.makedirs(artifact_run_dir, exist_ok=True)
        screenshot_dir = os.path.join(artifact_run_dir, "screenshots")
        os.makedirs(screenshot_dir, exist_ok=True)

        try:
            test_file = os.path.join(tmp_dir, "test.spec.js")
            with open(test_file, "w", encoding="utf-8") as f:
                f.write(test_code)

            # Playwright config
            pw_config = os.path.join(tmp_dir, "playwright.config.js")
            base_url_line = f"    baseURL: {json.dumps(target_url)}," if target_url else ""
            with open(pw_config, "w", encoding="utf-8") as f:
                f.write(f"""
const {{ defineConfig }} = require('@playwright/test');
module.exports = defineConfig({{
  testDir: '.',
  timeout: {settings.TEST_TIMEOUT_SECONDS * 1000},
  globalTimeout: {suite_timeout_s * 1000},
  use: {{
{base_url_line}
    browserName: {json.dumps(browser_to_run)},
    actionTimeout: {settings.PLAYWRIGHT_ACTION_TIMEOUT_MS},
    navigationTimeout: {settings.PLAYWRIGHT_NAVIGATION_TIMEOUT_MS},
    screenshot: 'on',
    video: 'off',
    viewport: {{ width: {run.viewport_width}, height: {run.viewport_height} }},
    headless: true,
  }},
  reporter: [['json', {{ outputFile: 'results.json' }}]],
}});
""")

            # Build environment for runner subprocess
            proc_env = {
                **os.environ,
                "NODE_PATH": node_modules_dir,
                "CI": "1",
                "PLAYWRIGHT_JSON_OUTPUT_NAME": "results.json",
            }
            # Preserve PLAYWRIGHT_BROWSERS_PATH only if explicitly configured with valid path
            custom_browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
            if custom_browser_path and custom_browser_path != "0":
                proc_env["PLAYWRIGHT_BROWSERS_PATH"] = custom_browser_path
            elif "PLAYWRIGHT_BROWSERS_PATH" in proc_env and proc_env["PLAYWRIGHT_BROWSERS_PATH"] == "0":
                del proc_env["PLAYWRIGHT_BROWSERS_PATH"]

            journal = Path(artifact_run_dir) / "execution.jsonl"
            proc_env["TESTSPHERE_STEP_LOG"] = str(journal)
            rows = {sr.order: sr for sr in step_results}
            offset = 0

            async def persist_progress():
                nonlocal offset
                offset, changed = read_step_journal(journal, rows, offset)
                if changed:
                    run.passed_steps = sum(sr.status == StepStatus.PASSED for sr in step_results)
                    run.failed_steps = sum(sr.status == StepStatus.FAILED for sr in step_results)
                    await db.commit()
                    last = changed[-1]
                    await _broadcast(run_id, {"type": "step.updated", "run_id": run_id,
                                     "step_order": last.order, "status": last.status.value, "title": last.title})

            reason = ""
            command = [node_exe, cli_path, "test", "--config", "playwright.config.js",
                       "--output", screenshot_dir, "test.spec.js"]
            deadline = time.monotonic() + subprocess_timeout_s
            with tempfile.TemporaryFile() as output:
                try:
                    with playwright_process(command, cwd=tmp_dir, env=proc_env,
                                            stdout=output, stderr=subprocess.STDOUT) as proc:
                        while proc.poll() is None:
                            await persist_progress()
                            await db.refresh(run, ["status"])
                            await db.commit()
                            if run.status == RunStatus.CANCELLED:
                                reason = "Execution cancelled."
                                break
                            if time.monotonic() >= deadline:
                                reason = f"Test execution timed out after {subprocess_timeout_s}s (suite limit {suite_timeout_s}s)."
                                break
                            await asyncio.sleep(0.4)
                finally:
                    await persist_progress()
                output.seek(0)
                diagnostics = output.read().decode("utf-8", errors="replace")
            results_path = Path(tmp_dir) / "results.json"
            pw_results = None
            if results_path.exists():
                try:
                    pw_results = json.loads(results_path.read_text(encoding="utf-8"))
                except ValueError as exc:
                    log.warning("tasks.json_report_parse_failed", error=str(exc))
            elif diagnostics.lstrip().startswith("{"):
                try:
                    pw_results = json.loads(diagnostics)
                except ValueError:
                    pass

            step_scenario_labels = {
                order: f"{info['id']}: {info['name']}"
                for order, info in scenario_meta.items()
            } or None

            summary = map_playwright_results(
                step_results=step_results,
                pw_results=pw_results,
                proc_returncode=proc.returncode or int(bool(reason)),
                proc_stderr=reason or diagnostics,
                browser_name=browser_to_run,
                step_scenario_map=step_scenario_labels,
            )

            # Final run status
            run.passed_steps = summary.passed_count
            run.failed_steps = summary.failed_count
            run.healed_steps = summary.healed_count
            await db.refresh(run, ["status"])
            if run.status != RunStatus.CANCELLED:
                run.status = summary.run_status
            if summary.error_message:
                run.error_message = summary.error_message

            run.finished_at = datetime.now(timezone.utc)
            if run.started_at and run.finished_at:
                run.duration_ms = int((run.finished_at - run.started_at).total_seconds() * 1000)

            # For a combined assessment publish terminal status together with both required reports.
            if security_result is None:
                await db.commit()

            # Copy any screenshots produced inside tmp_dir/screenshots to the persistent screenshot_dir
            tmp_screenshots = os.path.join(tmp_dir, "screenshots")
            if os.path.exists(tmp_screenshots):
                for img_file in os.listdir(tmp_screenshots):
                    if img_file.endswith(".png"):
                        src_path = os.path.join(tmp_screenshots, img_file)
                        dst_path = os.path.join(screenshot_dir, img_file)
                        try:
                            shutil.copy2(src_path, dst_path)
                        except Exception:
                            pass

            # Save screenshots as artifacts (including nested test-specific folders)
            if os.path.exists(screenshot_dir):
                for root_dir, _, files in os.walk(screenshot_dir):
                    for img_file in files:
                        if img_file.endswith(".png"):
                            stored_img_path = os.path.abspath(os.path.join(root_dir, img_file))
                            rel_name = os.path.relpath(stored_img_path, screenshot_dir).replace("\\", "/")
                            art = Artifact(
                                run_id=run_id,
                                kind=ArtifactKind.SCREENSHOT,
                                filename=rel_name,
                                stored_path=stored_img_path,
                                file_size=os.path.getsize(stored_img_path),
                                mime_type="image/png",
                                is_on_failure="failed" in img_file.lower(),
                            )
                            db.add(art)

            # Generate reports
            run_dict = {
                "id": run_id,
                "status": run.status.value,
                "started_at": run.started_at,
                "duration_ms": run.duration_ms,
                "total_steps": run.total_steps,
                "passed_steps": run.passed_steps,
                "failed_steps": run.failed_steps,
                "healed_steps": run.healed_steps,
                "step_results": [
                    {
                        "order": sr.order,
                        "title": sr.title,
                        "status": sr.status.value,
                        "duration_ms": sr.duration_ms,
                        "error_message": sr.error_message or (" ".join(sr.logs or []) if sr.status == StepStatus.SKIPPED else None),
                    }
                    for sr in step_results
                ],
            }

            quality = (plan_metadata.get("execution_metadata") or {}).get("plan_quality")
            if quality:
                from app.services.plan_quality import execution_metrics
                run_dict["verification"] = execution_metrics(steps, step_results, quality)

            if strategy:
                from app.services.strategy_report import summarize_strategy
                screenshots = [os.path.relpath(os.path.join(root, name), artifact_run_dir).replace(os.sep, "/")
                               for root, _, files in os.walk(screenshot_dir) for name in files if name.endswith(".png")]
                run_dict["strategy"] = summarize_strategy(strategy, plan_metadata["step_scenarios"],
                                                          run_dict["step_results"], screenshots)
            if security_result is not None:
                run_dict["security_assessment"] = security_result
            await _save_run_reports(db, run_id, run_dict)
            await db.commit()

        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        await _broadcast(run_id, {
            "type": "run.finished",
            "run_id": run_id,
            "status": run.status.value,
            "passed": run.passed_steps,
            "failed": run.failed_steps,
            "duration_ms": run.duration_ms,
        })


async def _execute_run(run_id: str, task_id: str, target_verified: bool = False):
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from app.database import AsyncSessionLocal
    from app.models import TestRun, RunStatus

    try:
        await _execute_claimed_run(run_id, task_id, target_verified)
    except Exception as exc:
        log.exception("tasks.execution_interrupted", run_id=run_id)
        async with AsyncSessionLocal() as db:
            run = await db.scalar(select(TestRun).options(selectinload(TestRun.step_results))
                                  .where(TestRun.id == run_id))
            if run and run.status in (RunStatus.QUEUED, RunStatus.RUNNING):
                finalize_interrupted_run(run, str(exc))
                await db.commit()
                await _broadcast(run_id, {"type": "run.error", "run_id": run_id, "error": str(exc)})
        raise


# ---------------------------------------------------------------------------
# Celery task definition
# ---------------------------------------------------------------------------

@celery_app.task(bind=True, name="testsphere.run_test_plan")
def run_test_plan(self: Task, run_id: str) -> dict:
    """Execute a test run in the background."""
    log.info("tasks.run_test_plan.started", run_id=run_id, task_id=self.request.id)
    try:
        _run_async(_execute_run(run_id, self.request.id))
        return {"status": "completed", "run_id": run_id}
    except Exception as exc:
        log.exception("tasks.run_test_plan.error", run_id=run_id, error=str(exc))
        return {"status": "error", "run_id": run_id, "error": str(exc)}


@celery_app.task(name="testsphere.cancel_run")
def cancel_run(run_id: str) -> dict:
    """Mark a run as cancelled."""
    async def _cancel():
        from app.database import AsyncSessionLocal
        from app.models import TestRun, RunStatus, StepResult, StepStatus
        from sqlalchemy import select
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(TestRun).where(TestRun.id == run_id))
            run = result.scalar_one_or_none()
            if run and run.status in (RunStatus.QUEUED, RunStatus.RUNNING):
                run.status = RunStatus.CANCELLED
                run.finished_at = datetime.now(timezone.utc)
                await db.commit()
            await _broadcast(run_id, {"type": "run.cancelled", "run_id": run_id})

    _run_async(_cancel())
    return {"status": "cancelled", "run_id": run_id}
