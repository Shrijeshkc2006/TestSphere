"""
TestSphere — Playwright Test-Step Result Mapper.
Parses Playwright JSON reporter output and maps execution results to TestSphere StepResult records.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import re
import json
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple

from app.models import StepResult, StepStatus, RunStatus, FailureKind

ANSI_REGEX = re.compile(r'\x1b\[[0-9;]*[a-zA-Z]')
STEP_ORDER_REGEX = re.compile(r'^(?:\[Step\s*(\d+)\]|Step\s+(\d+)[:\s-])\s*(.*)$', re.IGNORECASE)


def clean_ansi(text: Optional[str]) -> Optional[str]:
    """Strip ANSI escape sequences from text."""
    if not text:
        return text
    return ANSI_REGEX.sub('', text).strip()


def classify_failure_kind(error_message: Optional[str]) -> FailureKind:
    """Classify the failure kind based on error message content."""
    if not error_message:
        return FailureKind.APP_ERROR

    msg_lower = error_message.lower()
    if "timeout" in msg_lower or "timedout" in msg_lower or "timed out" in msg_lower:
        return FailureKind.TIMEOUT
    if any(k in msg_lower for k in ("expect(", "expect ", "assertion", "tobevisible", "tohavetext", "tocontaintext", "tohaveurl")):
        return FailureKind.ASSERTION
    if "locator" in msg_lower or "waiting for" in msg_lower or "element" in msg_lower:
        return FailureKind.LOCATOR
    if any(k in msg_lower for k in ("network", "net::", "fetch", "failed to load", "econnrefused")):
        return FailureKind.NETWORK

    return FailureKind.APP_ERROR


def parse_step_title(title: str) -> Tuple[Optional[int], str]:
    """
    Extract step order from title if present (e.g. 'Step 1: Navigate to page').
    Returns (order, clean_title).
    """
    if not title:
        return None, ""
    match = STEP_ORDER_REGEX.match(title)
    if match:
        order_str = match.group(1) or match.group(2)
        order = int(order_str)
        clean_title = match.group(3).strip()
        return order, clean_title
    return None, title.strip()


def extract_playwright_test_data(pw_results: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Traverse Playwright JSON reporter results and extract specs, test results, and steps.
    """
    result_data = {
        "is_valid": False,
        "test_status": None,
        "test_error": None,
        "test_duration_ms": 0,
        "steps": [],
        "specs": [],
        "errors": [],
    }

    if not pw_results or not isinstance(pw_results, dict):
        return result_data

    # Extract top-level errors if any
    top_errors = pw_results.get("errors", [])
    if isinstance(top_errors, list):
        for err in top_errors:
            if isinstance(err, dict) and "message" in err:
                result_data["errors"].append(clean_ansi(err["message"]))
            elif isinstance(err, str):
                result_data["errors"].append(clean_ansi(err))

    suites = pw_results.get("suites", [])
    if not isinstance(suites, list):
        return result_data

    all_specs = []
    def _collect_specs(suites_list):
        if not isinstance(suites_list, list):
            return
        for s in suites_list:
            if not isinstance(s, dict):
                continue
            for spec in s.get("specs", []):
                all_specs.append(spec)
            _collect_specs(s.get("suites", []))

    _collect_specs(suites)

    if not all_specs:
        return result_data

    result_data["is_valid"] = True

    # Aggregate all specs (supports independent scenario `test(...)` blocks)
    spec_statuses = []
    for spec in all_specs:
        tests = spec.get("tests", [])
        if not tests:
            continue
        test_obj = tests[0]
        results_list = test_obj.get("results", [])
        if not results_list:
            continue

        # Use the latest execution attempt
        test_run_res = results_list[-1]
        spec_status = test_run_res.get("status")
        spec_title = spec.get("title", "")
        spec_statuses.append(spec_status)
        result_data["test_duration_ms"] += test_run_res.get("duration", 0) or 0

        err_obj = test_run_res.get("error")
        if not err_obj and test_run_res.get("errors"):
            err_obj = test_run_res["errors"][0]
        spec_err = None
        if err_obj:
            spec_err = {
                "message": clean_ansi(err_obj.get("message")),
                "stack": clean_ansi(err_obj.get("stack", "")),
            }
            if result_data["test_error"] is None:
                result_data["test_error"] = spec_err

        spec_step_orders = []
        # Collect user steps (exclude internal hook steps)
        for step in test_run_res.get("steps", []):
            if not isinstance(step, dict):
                continue
            category = step.get("category")
            title = step.get("title", "")
            if category == "hook" or title in ("Before Hooks", "After Hooks"):
                continue

            step_err = step.get("error")
            # If the step itself has no direct error, check child steps
            if not step_err and step.get("steps"):
                for child in step["steps"]:
                    if isinstance(child, dict) and child.get("error"):
                        step_err = child["error"]
                        break

            err_payload = None
            if step_err:
                err_payload = {
                    "message": clean_ansi(step_err.get("message")),
                    "stack": clean_ansi(step_err.get("stack", "")),
                }

            parsed_order, _ = parse_step_title(title)
            if parsed_order is not None:
                spec_step_orders.append(parsed_order)

            result_data["steps"].append({
                "title": title,
                "duration_ms": step.get("duration", 0),
                "error": err_payload,
                "spec_title": spec_title,
                "spec_status": spec_status,
            })

        result_data["specs"].append({
            "title": spec_title,
            "status": spec_status,
            "error": spec_err,
            "step_orders": spec_step_orders,
        })

    if spec_statuses:
        if any(s in ("timedOut",) for s in spec_statuses):
            result_data["test_status"] = "timedOut"
        elif any(s in ("interrupted",) for s in spec_statuses):
            result_data["test_status"] = "interrupted"
        elif any(s in ("failed", "unexpected") for s in spec_statuses):
            result_data["test_status"] = "failed"
        else:
            result_data["test_status"] = spec_statuses[-1]

    return result_data


@dataclass
class MappingSummary:
    run_status: RunStatus
    error_message: Optional[str]
    passed_count: int
    failed_count: int
    healed_count: int
    total_duration_ms: Optional[int]
    skipped_count: int = 0


def map_playwright_results(
    step_results: List[StepResult],
    pw_results: Optional[Dict[str, Any]],
    proc_returncode: int,
    proc_stderr: str = "",
    proc_stdout: str = "",
    browser_name: str = "chromium",
    step_scenario_map: Optional[Dict[int, str]] = None,
) -> MappingSummary:
    """
    Map Playwright execution results to StepResult objects and determine run status.
    """
    now = datetime.now(timezone.utc)
    extracted = extract_playwright_test_data(pw_results)

    known = {sr.order: sr for sr in step_results}
    error = extracted["test_error"] or {}
    detail = clean_ansi(proc_stderr or proc_stdout or "")[:1600]
    reason = error.get("message") or next(iter(extracted["errors"]), None) or detail
    if not extracted["is_valid"] and proc_returncode:
        reason = f"Playwright exited with code {proc_returncode} before producing a complete report." + (
            f" {reason}" if reason else ""
        )
    if not reason:
        reason = f"Playwright exited with code {proc_returncode} without a complete report."
    if "Executable doesn't exist" in reason:
        reason = f"Playwright browser binary missing for {browser_name}. {reason}"

    # Only numbered user steps can identify a plan row. Internal hooks, retry
    # diagnostics and suite-level errors cannot establish which step ran.
    for entry in extracted["steps"]:
        title = entry["title"]
        skipped = re.match(r"^Skipped step (\d+): (.*)", title, re.DOTALL)
        order = int(skipped[1]) if skipped else parse_step_title(title)[0]
        sr = known.get(order)
        if sr is None or sr.status not in (None, StepStatus.PENDING, StepStatus.RUNNING):
            continue
        if skipped:
            sr.status = StepStatus.SKIPPED
            sr.logs = [skipped[2]]
        elif entry["duration_ms"] < 0 or (
            sr.status == StepStatus.RUNNING and not entry["error"]
            and entry["spec_status"] in ("interrupted", "timedOut")
        ):
            sr.status = StepStatus.RUNNING
        else:
            _apply_step_result(sr, entry, now)

    incomplete = False
    for sr in step_results:
        if sr.status == StepStatus.RUNNING:
            sr.status = StepStatus.FAILED
            sr.finished_at = now
            sr.error_message = f"Step interrupted before completion. {reason}"
            sr.failure_kind = classify_failure_kind(sr.error_message)
        elif sr.status in (None, StepStatus.PENDING):
            incomplete = True
            sr.status = StepStatus.SKIPPED
            scenario = (step_scenario_map or {}).get(sr.order, "this scenario")
            sr.logs = [f"No execution recorded for step {sr.order} in {scenario}. {reason}"]

    passed_count = sum(1 for sr in step_results if sr.status == StepStatus.PASSED)
    failed_count = sum(1 for sr in step_results if sr.status == StepStatus.FAILED)
    healed_count = sum(1 for sr in step_results if sr.status == StepStatus.HEALED)
    skipped_count = sum(1 for sr in step_results if sr.status == StepStatus.SKIPPED)

    # Determine final run status
    if failed_count:
        run_status = RunStatus.FAILED
        run_error = next(sr.error_message for sr in step_results if sr.status == StepStatus.FAILED)
    elif not step_results and not proc_returncode and not extracted["errors"]:
        run_status, run_error = RunStatus.PASSED, None
    elif (proc_returncode or incomplete or not extracted["is_valid"] or extracted["errors"]
          or extracted["test_status"] not in ("passed", "expected")):
        run_status, run_error = RunStatus.ERROR, reason
    else:
        run_status, run_error = RunStatus.PASSED, None

    return MappingSummary(
        run_status=run_status,
        error_message=run_error,
        passed_count=passed_count,
        failed_count=failed_count,
        healed_count=healed_count,
        total_duration_ms=extracted.get("test_duration_ms", 0),
        skipped_count=skipped_count,
    )


def _apply_step_result(sr: StepResult, pw_step: Dict[str, Any], timestamp: datetime):
    """Update a StepResult with Playwright step output."""
    sr.started_at = timestamp
    sr.finished_at = timestamp
    sr.duration_ms = int(pw_step.get("duration_ms", 0) or 0)

    pw_err = pw_step.get("error")
    if pw_err:
        sr.status = StepStatus.FAILED
        sr.error_message = pw_err.get("message", "Step failed")
        sr.stack_trace = pw_err.get("stack", "")
        sr.failure_kind = classify_failure_kind(sr.error_message)
    else:
        sr.status = StepStatus.PASSED
        sr.error_message = None
        sr.stack_trace = None
        sr.failure_kind = None


def apply_step_event(sr: StepResult, event: dict) -> None:
    """Journal entries are ordered. A terminal result survives replays and interruption."""
    if sr.status not in (StepStatus.PENDING, StepStatus.RUNNING):
        return
    status = StepStatus(event["status"])
    timestamp = datetime.fromtimestamp(event["time"] / 1000, tz=timezone.utc)
    if status == StepStatus.RUNNING:
        sr.started_at = timestamp
    elif status == StepStatus.SKIPPED:
        sr.logs = [event["message"]]
    else:
        sr.finished_at = timestamp
        if sr.started_at:
            start = sr.started_at.replace(tzinfo=timezone.utc)
            sr.duration_ms = max(0, int((timestamp - start).total_seconds() * 1000))
        if status == StepStatus.FAILED:
            sr.error_message = clean_ansi(event["message"])
            sr.stack_trace = clean_ansi(event.get("stack"))
            sr.failure_kind = classify_failure_kind(sr.error_message)
    sr.status = status


def read_step_journal(path: Path, rows: dict, offset: int = 0):
    """Ignore a final partial write. Its bytes will be read again on the next poll."""
    changed = []
    if path.exists():
        with path.open("rb") as stream:
            stream.seek(offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                event = json.loads(line)
                row = rows[event["order"]]
                apply_step_event(row, event)
                changed.append(row)
                offset = stream.tell()
    return offset, changed


def finalize_interrupted_run(run, reason: str) -> None:
    from app.config import settings

    rows = {sr.order: sr for sr in run.step_results}
    read_step_journal(Path(settings.ARTIFACT_DIR) / run.id / "execution.jsonl", rows)
    summary = map_playwright_results(run.step_results, None, 1, proc_stderr=reason)
    run.status = summary.run_status
    run.error_message = reason
    run.finished_at = datetime.now(timezone.utc)
    if run.started_at:
        start = run.started_at.replace(tzinfo=timezone.utc)
        run.duration_ms = int((run.finished_at - start).total_seconds() * 1000)
    run.passed_steps = summary.passed_count
    run.failed_steps = summary.failed_count


def reconcile_expired_run(run) -> None:
    """A killed worker cannot commit a terminal state. Recover on the next run read."""
    if run.status != RunStatus.RUNNING or not run.started_at:
        return
    from app.workers.celery_app import celery_app

    elapsed = datetime.now(timezone.utc) - run.started_at.replace(tzinfo=timezone.utc)
    if elapsed.total_seconds() > celery_app.conf.task_time_limit:
        finalize_interrupted_run(run, "Worker stopped reporting before its hard execution deadline.")
