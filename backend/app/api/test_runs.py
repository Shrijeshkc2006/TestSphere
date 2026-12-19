"""Test runs router."""
import asyncio
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import get_db
from app.models import User, Project, TestPlan, TestRun, StepResult, RunStatus, SecurityAssessment, ProjectAnalysis, TestPlanStatus
from app.security.engine import CATEGORIES
from app.schemas import TestRunCreate, TestRunOut
from app.auth import get_current_user
from app.services.result_mapper import reconcile_expired_run
from app.services.playwright_connectivity import check_target_reachable_via_playwright

router = APIRouter()


async def _get_run_or_404(run_id: str, user: User, db: AsyncSession) -> TestRun:
    result = await db.execute(
        select(TestRun)
        .join(Project)
        .options(
            selectinload(TestRun.step_results).selectinload(StepResult.heal_attempts),
            selectinload(TestRun.step_results).selectinload(StepResult.artifacts),
            selectinload(TestRun.artifacts),
        )
        .where(TestRun.id == run_id, Project.owner_id == user.id)
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Test run not found")
    reconcile_expired_run(run)
    return run


@router.get("/project/{project_id}", response_model=list[TestRunOut])
async def list_runs(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=20, le=100),
    offset: int = Query(default=0, ge=0),
):
    result = await db.execute(
        select(TestRun)
        .join(Project)
        .options(
            selectinload(TestRun.step_results).selectinload(StepResult.heal_attempts),
            selectinload(TestRun.step_results).selectinload(StepResult.artifacts),
            selectinload(TestRun.artifacts),
        )
        .where(TestRun.project_id == project_id, Project.owner_id == current_user.id)
        .order_by(desc(TestRun.created_at))
        .limit(limit).offset(offset)
    )
    runs = result.scalars().all()
    for run in runs:
        reconcile_expired_run(run)
    return [TestRunOut.model_validate(r) for r in runs]


@router.get("/security/categories")
async def security_categories(current_user: User = Depends(get_current_user)):
    return CATEGORIES


@router.post("", response_model=TestRunOut, status_code=201)
async def create_run(
    data: TestRunCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Verify ownership
    proj = await db.execute(
        select(Project).where(Project.id == data.project_id, Project.owner_id == current_user.id)
    )
    project = proj.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    categories = data.security_categories
    analysis = None
    if categories is not None or data.security_analysis_id is not None:
        if not categories or len(set(categories)) != len(categories) or set(categories) - CATEGORIES.keys():
            raise HTTPException(422, "Choose distinct supported security categories.")
        analysis = await db.get(ProjectAnalysis, data.security_analysis_id) if data.security_analysis_id else None
        if not analysis or analysis.project_id != project.id or analysis.status != "completed" or analysis.target_url != project.target_url:
            raise HTTPException(409, "Select a completed intelligence snapshot for the current project and target.")
        if data.generated_test_id:
            raise HTTPException(422, "Select an approved functional plan or run the assessment alone.")
    strategy = None
    # Verify plan belongs to project if provided
    if data.test_plan_id:
        plan_result = await db.execute(
            select(TestPlan).where(TestPlan.id == data.test_plan_id, TestPlan.project_id == data.project_id)
        )
        plan = plan_result.scalar_one_or_none()
        if not plan:
            raise HTTPException(status_code=404, detail="Test plan not found")

        if analysis and plan.status != TestPlanStatus.APPROVED:
            raise HTTPException(422, "Approve the functional plan before combining it with a security assessment.")

        from app.api.test_plans import enforce_plan_quality, approved_strategy, _load_plan_metadata
        strategy = approved_strategy(plan, project.target_url, _load_plan_metadata(plan.id))
        if strategy and data.generated_test_id:
            raise HTTPException(422, 'Use the approved plan directly.')
        enforce_plan_quality(plan.id)

    # Pre-run Playwright connectivity verification when executing locally (no remote Redis worker)
    redis_up = settings.REDIS_AVAILABLE
    if project.target_url and not redis_up and not strategy and not (analysis and not data.test_plan_id):
        probe = await asyncio.to_thread(
            check_target_reachable_via_playwright,
            project.target_url,
            data.browser,
        )
        if not probe.reachable:
            raise HTTPException(
                status_code=502,
                detail=probe.error or f"Target application '{project.target_url}' is unreachable from Playwright.",
            )

    run = TestRun(
        project_id=data.project_id,
        test_plan_id=data.test_plan_id,
        generated_test_id=data.generated_test_id,
        browser=data.browser,
        viewport_width=data.viewport_width,
        viewport_height=data.viewport_height,
        status=RunStatus.QUEUED,
    )
    db.add(run)
    if analysis:
        await db.flush()
        db.add(SecurityAssessment(run_id=run.id, analysis_id=analysis.id, categories=categories))
    # A worker uses a separate connection and must be able to see the queued row.
    await db.commit()

    run_id = run.id

    # Dispatch Celery task in background if Redis AND an active Celery worker are reachable;
    # otherwise execute directly in a background thread so runs never stay stuck in QUEUED.
    def _dispatch():
        if redis_up:
            try:
                from app.workers.celery_app import celery_app
                from app.workers.tasks import run_test_plan
                active_workers = celery_app.control.inspect(timeout=0.5).ping()
                if active_workers:
                    run_test_plan.delay(run_id)
                    return
                import structlog
                structlog.get_logger().warning("test_runs.no_active_celery_workers_running_direct", run_id=run_id)
            except Exception as exc:
                import structlog
                structlog.get_logger().warning("test_runs.celery_unavailable_running_direct", run_id=run_id, error=str(exc))

        try:
            import threading
            import structlog
            from app.workers.tasks import _run_async, _execute_run
            _log = structlog.get_logger()

            def _run_in_thread():
                try:
                    _run_async(_execute_run(run_id, "direct", target_verified=not redis_up))
                except Exception as e2:
                    _log.error("test_runs.direct_run_failed", run_id=run_id, error=str(e2))

            t = threading.Thread(target=_run_in_thread, daemon=True)
            t.start()
        except Exception as e2:
            import structlog
            structlog.get_logger().error("test_runs.dispatch_failed", run_id=run_id, error=str(e2))

    background_tasks.add_task(_dispatch)

    result = await db.execute(
        select(TestRun)
        .options(
            selectinload(TestRun.step_results).selectinload(StepResult.heal_attempts),
            selectinload(TestRun.step_results).selectinload(StepResult.artifacts),
            selectinload(TestRun.artifacts),
        )
        .where(TestRun.id == run_id)
    )
    return TestRunOut.model_validate(result.scalar_one())


@router.get("/{run_id}", response_model=TestRunOut)
async def get_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    import json
    from pathlib import Path
    from app.models import ArtifactKind

    run = await _get_run_or_404(run_id, current_user, db)
    result = TestRunOut.model_validate(run)
    assessment = await db.get(SecurityAssessment,run.id)
    if assessment:
        result.security_assessment = dict(analysis_id=assessment.analysis_id, selected=assessment.categories,
                                          completed=assessment.completed, result=assessment.result)
    report = next((a for a in run.artifacts if a.kind == ArtifactKind.REPORT_JSON), None)
    if report:
        try:
            saved = json.loads(await asyncio.to_thread(Path(report.stored_path).read_text, encoding="utf-8"))
            result.verification = saved.get("verification")
        except (ValueError, OSError):
            pass
    return result


@router.post("/{run_id}/cancel", response_model=TestRunOut)
async def cancel_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    run = await _get_run_or_404(run_id, current_user, db)
    if run.status not in (RunStatus.QUEUED, RunStatus.RUNNING):
        raise HTTPException(status_code=400, detail="Run cannot be cancelled in its current state")

    run.status = RunStatus.CANCELLED
    from datetime import datetime, timezone
    run.finished_at = datetime.now(timezone.utc)
    await db.flush()

    # Revoke Celery task if known
    if run.celery_task_id:
        try:
            from app.workers.celery_app import celery_app
            celery_app.control.revoke(run.celery_task_id, terminate=False)
        except Exception:
            pass

    return TestRunOut.model_validate(run)
