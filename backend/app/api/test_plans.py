"""Test plans router."""
import asyncio
import json
from pathlib import Path
from typing import Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.orm import selectinload

import structlog

from app.config import settings
from app.database import get_db
from app.models import User, Project, ProjectAnalysis, TestPlan, TestStep, GeneratedTest, TestPlanStatus
from app.schemas import (
    TestPlanCreate, TestPlanOut, TestPlanGenerateRequest,
    TestStepCreate, TestStepOut, GeneratedTestOut,
)
from app.auth import get_current_user
from app.services.ai_service import (
    _GROQ_TEST_PLAN_JSON_SCHEMA,
    _PLAN_SYSTEM_PROMPT,
    _PLAN_USER_TEMPLATE,
    generate_test_plan,
    get_last_token_usage,
    AIAuthenticationError,
    AIConfigurationError,
    AIConnectivityError,
    AIResponseFormatError,
    AIQuotaExceededError,
    AIServiceUnavailableError,
    AITimeoutError,
)
from app.services.playwright_connectivity import (
    inspect_target_dom,
    verify_selectors_against_dom,
)
from app.services.test_generator import (
    generate_playwright_test,
    extract_step_scenario_mapping,
)
from app.services.project_intelligence_context import assemble_budgeted_generation_context

log = structlog.get_logger()
router = APIRouter()


def _plan_metadata_path(plan_id: str) -> Path:
    meta_dir = Path(settings.ARTIFACT_DIR).resolve() / "plans"
    meta_dir.mkdir(parents=True, exist_ok=True)
    return meta_dir / f"{plan_id}.json"


def _save_plan_metadata(
    plan_id: str,
    total_test_cases: int,
    test_cases: list[dict],
    execution_metadata: Optional[Dict[str, Any]],
    step_scenarios: Optional[Dict[str, str]] = None,
) -> None:
    try:
        payload = {
            "total_test_cases": total_test_cases,
            "test_cases": test_cases,
            "execution_metadata": execution_metadata or {},
            "step_scenarios": step_scenarios or {},
        }
        _plan_metadata_path(plan_id).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except Exception as exc:
        log.warning("test_plans.metadata_save_failed", plan_id=plan_id, error=str(exc))


def _load_plan_metadata(plan_id: str) -> Dict[str, Any]:
    path = _plan_metadata_path(plan_id)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("test_plans.metadata_read_failed", plan_id=plan_id, error=str(exc))
    return {}


def enforce_plan_quality(plan_id: str) -> None:
    quality = (_load_plan_metadata(plan_id).get("execution_metadata") or {}).get("plan_quality") or {}
    if quality.get("status") == "invalid":
        reasons = [f"{i['case']}: {i['message']}" for i in quality["issues"] if i["severity"] in ("error", "block")]
        raise HTTPException(status_code=422, detail="Plan needs revision. " + " ".join(reasons))


def approved_strategy(plan, target, meta):
    if not (plan.requirements or "").startswith("Approved strategy "):
        return None
    strategy = (meta.get("execution_metadata") or {}).get("strategy") or {}
    if (not strategy.get("routes") or strategy.get("target") != target
            or plan.requirements != f"Approved strategy {strategy.get('id')}"
            or not meta.get("step_scenarios")):
        raise HTTPException(409, "The approved strategy or its target changed. Generate a new approval.")
    return strategy


def _delete_plan_metadata(plan_id: str) -> None:
    path = _plan_metadata_path(plan_id)
    if path.exists():
        try:
            path.unlink()
        except Exception:
            pass


def _serialize_plan(plan: TestPlan) -> TestPlanOut:
    out = TestPlanOut.model_validate(plan)
    meta = _load_plan_metadata(plan.id)
    if meta:
        out.total_test_cases = meta.get("total_test_cases", len(out.steps))
        out.test_cases = meta.get("test_cases", [])
        out.execution_metadata = meta.get("execution_metadata")
    else:
        out.total_test_cases = len(out.steps)
        out.test_cases = [
            {
                "id": f"TC-{idx:03d}",
                "name": step.title,
                "description": step.description or step.title,
                "category": "End-to-End",
                "priority": "medium",
                "test_type": "UI",
                "preconditions": [],
                "steps": [f"1. {step.action_type}: {step.title}"],
                "expected_result": step.assertion or f"Step '{step.title}' completes",
                "selectors": [step.selector] if step.selector else [],
                "execution_metadata": {"step_order": step.order},
            }
            for idx, step in enumerate(out.steps, start=1)
        ]
        out.execution_metadata = {"total_steps": len(out.steps)}
    return out


async def _get_plan_or_404(plan_id: str, user: User, db: AsyncSession) -> TestPlan:
    result = await db.execute(
        select(TestPlan)
        .join(Project)
        .options(selectinload(TestPlan.steps))
        .where(TestPlan.id == plan_id, Project.owner_id == user.id)
    )
    plan = result.scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Test plan not found")
    return plan


@router.get("/project/{project_id}", response_model=list[TestPlanOut])
async def list_plans(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(TestPlan)
        .join(Project)
        .options(selectinload(TestPlan.steps))
        .where(TestPlan.project_id == project_id, Project.owner_id == current_user.id)
    )
    return [_serialize_plan(p) for p in result.scalars().all()]


@router.post("", response_model=TestPlanOut, status_code=201)
async def create_plan(
    data: TestPlanCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    proj = await db.execute(
        select(Project).where(Project.id == data.project_id, Project.owner_id == current_user.id)
    )
    if not proj.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Project not found")

    plan = TestPlan(
        project_id=data.project_id,
        name=data.name,
        requirements=data.requirements,
        status=TestPlanStatus.DRAFT,
    )
    db.add(plan)
    await db.flush()

    if data.steps:
        for step_data in data.steps:
            step = TestStep(plan_id=plan.id, **step_data.model_dump())
            db.add(step)

    await db.flush()

    result = await db.execute(
        select(TestPlan).options(selectinload(TestPlan.steps)).where(TestPlan.id == plan.id)
    )
    return _serialize_plan(result.scalar_one())


@router.post("/generate", response_model=TestPlanOut, status_code=201)
async def generate_plan(
    data: TestPlanGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate a complete test plan from requirements using exactly ONE Gemini API request."""
    proj_result = await db.execute(
        select(Project).where(Project.id == data.project_id, Project.owner_id == current_user.id)
    )
    project = proj_result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    dom_result = None
    if project.target_url and settings.AI_DOM_GROUNDING_ENABLED and settings.AI_AVAILABLE:
        try:
            dom_result = await asyncio.to_thread(inspect_target_dom, project.target_url)
        except Exception as dom_exc:
            log.warning("test_plans.dom_grounding_skipped", project_id=data.project_id, error=str(dom_exc))

    # Consume stored Project Intelligence + live DOM grounding strictly within prompt token budget (0 extra AI calls)
    analysis_res = await db.execute(
        select(ProjectAnalysis)
        .where(ProjectAnalysis.project_id == data.project_id)
        .order_by(desc(ProjectAnalysis.created_at))
        .limit(1)
    )
    latest_analysis = analysis_res.scalar_one_or_none()
    assembled = assemble_budgeted_generation_context(
        system_prompt=_PLAN_SYSTEM_PROMPT,
        user_template=_PLAN_USER_TEMPLATE,
        response_schema=_GROQ_TEST_PLAN_JSON_SCHEMA,
        target_url=project.target_url,
        framework=project.framework,
        requirements=data.requirements,
        project_description=project.description,
        dom_result=dom_result,
        analysis_data=latest_analysis.analysis_data if latest_analysis else None,
    )
    generation_context = assembled.get("generation_context")
    token_budget_report = assembled.get("token_budget_report") or {}
    intel_selection_meta = None
    if latest_analysis and latest_analysis.analysis_data:
        intel_selection_meta = {
            "analysis_id": latest_analysis.id,
            **(assembled.get("selection_summary") or {}),
        }

    log.info(
        "test_plans.prompt_token_budget",
        project_id=data.project_id,
        estimated_total_input_tokens=token_budget_report.get("estimated_total_input_tokens"),
        token_budget_target=token_budget_report.get("token_budget_target"),
        dom_grounding_tokens=token_budget_report.get("dom_grounding_tokens"),
        project_intelligence_tokens=token_budget_report.get("project_intelligence_tokens"),
        budget_reached=token_budget_report.get("budget_reached"),
        within_budget=token_budget_report.get("within_budget"),
    )

    try:
        ai_plan = await generate_test_plan(
            requirements=data.requirements,
            target_url=project.target_url,
            framework=project.framework,
            context=generation_context,
            plan_name=data.name,
        )
    except AIQuotaExceededError as exc:
        log.warning(
            "test_plans.ai_quota_exceeded",
            project_id=data.project_id,
            retry_after=exc.retry_after_seconds,
            daily_quota=getattr(exc, "is_daily_quota", False),
        )
        headers = {"Retry-After": str(exc.retry_after_seconds)} if exc.retry_after_seconds else None
        raise HTTPException(status_code=429, detail=str(exc), headers=headers)
    except AIServiceUnavailableError as exc:
        log.warning("test_plans.ai_service_unavailable", project_id=data.project_id, error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc))
    except AITimeoutError as exc:
        log.warning("test_plans.ai_timeout", project_id=data.project_id, error=str(exc))
        raise HTTPException(status_code=504, detail=str(exc))
    except AIAuthenticationError as exc:
        log.error("test_plans.ai_auth_failed", project_id=data.project_id, error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc))
    except AIConfigurationError as exc:
        log.error("test_plans.ai_not_configured", project_id=data.project_id, error=str(exc))
        raise HTTPException(status_code=503, detail=str(exc))
    except AIResponseFormatError as exc:
        log.error("test_plans.ai_malformed_response", project_id=data.project_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"AI returned a malformed test plan: {exc}")
    except AIConnectivityError as exc:
        log.error("test_plans.ai_connectivity_failed", project_id=data.project_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"AI service unavailable: {exc}")
    except Exception as exc:
        log.error("test_plans.ai_unexpected_error", project_id=data.project_id, error_type=type(exc).__name__, error=str(exc))
        raise HTTPException(status_code=502, detail=f"AI generation failed: {exc}")

    from app.services.plan_quality import ground_declared_links, remove_redundant_assertion_waits
    remove_redundant_assertion_waits(ai_plan)
    adjustments = ground_declared_links(ai_plan, (latest_analysis.analysis_data or {}) if latest_analysis else {}, project.target_url)
    if adjustments:
        ai_plan.execution_metadata["grounded_link_adjustments"] = adjustments
        ai_plan.warnings.extend(f"Step {a['step']} uses the unique observed link on {a['route']}: {a['selector']}" for a in adjustments)

    if dom_result and dom_result.inspected:
        sel_check = verify_selectors_against_dom(
            dom_result,
            [s.selector for s in ai_plan.steps if s.selector],
            select_steps=[
                {"order": s.order, "selector": s.selector, "value": s.value}
                for s in ai_plan.steps
                if s.action_type == "select" and s.selector
            ],
        )
        ai_plan.execution_metadata = {
            **(ai_plan.execution_metadata or {}),
            "selector_verification": sel_check,
        }
        unmatched = sel_check.get("unmatched_testid_selectors") or []
        if unmatched:
            ai_plan.warnings = list(ai_plan.warnings or []) + [
                f"Unverified data-testid selector(s) not observed on inspected routes ({', '.join(sel_check.get('visited_urls', [])[:3])}): {', '.join(unmatched[:8])}"
            ]
        missing_opts = sel_check.get("missing_select_options") or []
        if missing_opts:
            opt_notes = [
                f"step {m['order']} ({m['selector']} value={m['value']!r}: {m['reason']}, available={m['available_values']})"
                for m in missing_opts[:5]
            ]
            ai_plan.warnings = list(ai_plan.warnings or []) + [
                f"Unverified <select> option value(s): {'; '.join(opt_notes)}"
            ]

    ai_plan.execution_metadata = {
        **(ai_plan.execution_metadata or {}),
        "token_budget_report": {
            **token_budget_report,
            "provider_reported_usage": get_last_token_usage(),
        },
    }
    if intel_selection_meta:
        ai_plan.execution_metadata = {
            **(ai_plan.execution_metadata or {}),
            "project_intelligence_used": True,
            "project_intelligence": intel_selection_meta,
        }

    from app.services.plan_quality import assess_plan
    from app.services.feature_strategy import build_strategy
    analysis_data = latest_analysis.analysis_data if latest_analysis else {}
    quality = assess_plan(ai_plan, analysis_data or {}, dom_result, project.target_url, data.requirements)
    if any(i["severity"] == "error" for i in quality["issues"]):
        problems = [f"{i['case']} step {i['step']}: {i['message']}" for i in quality["issues"] if i["severity"] == "error"]
        raise HTTPException(status_code=422, detail="Invalid generated plan. " + " ".join(problems))
    ai_plan.execution_metadata["plan_quality"] = quality
    ai_plan.execution_metadata["test_strategy"] = build_strategy(analysis_data or {}, data.requirements)
    if quality["issues"]:
        ai_plan.warnings = [*ai_plan.warnings, *dict.fromkeys(
            f"{i['case'] or 'Plan'}: {i['message']}" for i in quality["issues"])]
    plan = TestPlan(
        project_id=data.project_id,
        name=ai_plan.name,
        requirements=data.requirements,
        status=TestPlanStatus.PENDING_REVIEW,
        ai_assumptions=ai_plan.assumptions,
        ai_warnings=ai_plan.warnings,
    )
    db.add(plan)
    await db.flush()

    for step_data in ai_plan.steps:
        step = TestStep(
            plan_id=plan.id,
            order=step_data.order,
            title=step_data.title,
            description=step_data.description,
            action_type=step_data.action_type,
            selector=step_data.selector,
            value=step_data.value,
            assertion=step_data.assertion,
            timeout_ms=step_data.timeout_ms,
            retry_count=step_data.retry_count,
            is_sensitive=step_data.is_sensitive,
        )
        db.add(step)

    await db.flush()

    _save_plan_metadata(
        plan_id=plan.id,
        total_test_cases=ai_plan.total_test_cases,
        test_cases=[tc.model_dump() for tc in ai_plan.test_cases],
        execution_metadata=ai_plan.execution_metadata,
        step_scenarios={
            str(s.order): s.test_case_id
            for s in ai_plan.steps
            if s.test_case_id
        },
    )

    result = await db.execute(
        select(TestPlan).options(selectinload(TestPlan.steps)).where(TestPlan.id == plan.id)
    )
    return _serialize_plan(result.scalar_one())


@router.get("/{plan_id}", response_model=TestPlanOut)
async def get_plan(
    plan_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return _serialize_plan(await _get_plan_or_404(plan_id, current_user, db))


@router.patch("/{plan_id}/approve", response_model=TestPlanOut)
async def approve_plan(
    plan_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    plan = await _get_plan_or_404(plan_id, current_user, db)
    enforce_plan_quality(plan_id)
    plan.status = TestPlanStatus.APPROVED
    await db.flush()
    return _serialize_plan(plan)


@router.patch("/{plan_id}/steps/{step_id}", response_model=TestStepOut)
async def update_step(
    plan_id: str,
    step_id: str,
    data: TestStepCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    plan = await _get_plan_or_404(plan_id, current_user, db)
    if (plan.requirements or "").startswith("Approved strategy "):
        raise HTTPException(409, "Edit the proposed strategy and approve a new plan.")
    step = next((s for s in plan.steps if s.id == step_id), None)
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    from app.services.ai_service import AITestPlan, AITestStep
    from app.services.plan_quality import assess_plan
    meta = _load_plan_metadata(plan_id)
    execution = meta.get("execution_metadata") or {}
    mapping = dict(meta.get("step_scenarios") or {})
    if "plan_quality" in execution and data.order != step.order:
        if any(s.order == data.order for s in plan.steps):
            raise HTTPException(status_code=422, detail="Step order already exists.")
        if str(step.order) in mapping:
            mapping[str(data.order)] = mapping.pop(str(step.order))
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(step, field, value)
    if "plan_quality" in execution:
        from pydantic import ValidationError
        try:
            updated = AITestPlan(name=plan.name, test_cases=meta["test_cases"], steps=[
                AITestStep(**{k: getattr(s, k) for k in TestStepCreate.model_fields},
                           test_case_id=mapping.get(str(s.order))) for s in sorted(plan.steps, key=lambda s: s.order)])
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        project = await db.get(Project, plan.project_id)
        analysis_id = (execution.get("project_intelligence") or {}).get("analysis_id")
        analysis = await db.get(ProjectAnalysis, analysis_id) if analysis_id else None
        execution["plan_quality"] = assess_plan(updated, analysis.analysis_data if analysis else {}, None,
                                                project.target_url, plan.requirements)
        await db.flush()
        _save_plan_metadata(plan_id, meta["total_test_cases"], meta["test_cases"], execution, mapping)
    else:
        await db.flush()
    return TestStepOut.model_validate(step)


@router.post("/{plan_id}/generate-code", response_model=GeneratedTestOut, status_code=201)
async def generate_code(
    plan_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate Playwright test code locally from the approved test plan (zero AI calls)."""
    plan = await _get_plan_or_404(plan_id, current_user, db)
    proj_res = await db.execute(select(Project).where(Project.id == plan.project_id))
    proj = proj_res.scalar_one_or_none()
    meta = _load_plan_metadata(plan.id)
    strategy = approved_strategy(plan, proj.target_url, meta)
    scenario_map = extract_step_scenario_mapping(meta)

    step_dicts = [
        {
            "order": s.order, "title": s.title, "description": s.description,
            "action_type": s.action_type, "selector": s.selector,
            "value": s.value, "assertion": s.assertion,
            "timeout_ms": s.timeout_ms, "retry_count": s.retry_count,
            "is_sensitive": s.is_sensitive,
            "test_case_id": scenario_map.get(s.order, {}).get("id"),
            "test_case_name": scenario_map.get(s.order, {}).get("name"),
        }
        for s in plan.steps
    ]

    code = generate_playwright_test(
        plan_name=plan.name,
        steps=step_dicts,
        default_start_url=proj.target_url if proj else None,
        approved_routes=strategy['routes'] if strategy else None,
        step_routes=strategy.get('step_routes') if strategy else None,
    )
    filename = f"{plan.name.lower().replace(' ', '_')}_v{plan.version + 1}.spec.js"

    gen = GeneratedTest(
        plan_id=plan_id,
        filename=filename,
        content=code,
        version=plan.version + 1,
    )
    db.add(gen)
    plan.version += 1
    if not strategy:
        plan.status = TestPlanStatus.GENERATING
    await db.flush()
    return GeneratedTestOut.model_validate(gen)


@router.delete("/{plan_id}", status_code=204)
async def delete_plan(
    plan_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    plan = await _get_plan_or_404(plan_id, current_user, db)
    await db.delete(plan)
    _delete_plan_metadata(plan_id)
