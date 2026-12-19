"""
Project Analysis router (Phase 1).

Endpoints:
- POST /api/projects/analyze-and-create
- POST /api/projects/{project_id}/analyze
- GET  /api/projects/{project_id}/analysis
- GET  /api/projects/{project_id}/analysis/download/{fmt}
"""
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import Project, ProjectAnalysis, ProjectType, Upload, User, new_uuid
from app.schemas import (
    AnalyzeAndCreateProjectRequest,
    AnalyzeAndCreateProjectResponse,
    AnalyzeExistingProjectRequest,
    ProjectAnalysisHistoryItem,
    ProjectAnalysisOut,
    ProjectOut,
    ZipUrlMatchValidation,
)
from app.services.project_analysis_report import generate_and_save_analysis_reports
from app.services.project_analyzer import run_local_project_analysis
from app.services.url_validator import validate_url

router = APIRouter()


def _serialize_analysis(a: ProjectAnalysis) -> ProjectAnalysisOut:
    data = a.analysis_data or {}
    meta = data.get("metadata") or {}
    return ProjectAnalysisOut(
        id=a.id,
        project_id=a.project_id,
        upload_id=a.upload_id,
        target_url=a.target_url,
        status=a.status,
        match_status=a.match_status,
        match_confidence=a.match_confidence,
        analysis_version=meta.get("schema_version") or meta.get("analyzer_version"),
        summary=a.summary,
        analysis_data=data,
        has_html_report=bool(a.report_html_path and os.path.exists(a.report_html_path)),
        has_pdf_report=bool(a.report_pdf_path and os.path.exists(a.report_pdf_path)),
        has_json_report=bool(a.report_json_path and os.path.exists(a.report_json_path)),
        created_at=a.created_at,
        updated_at=a.updated_at,
    )


async def _get_owned_project(project_id: str, user: User, db: AsyncSession) -> Project:
    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.owner_id == user.id)
    )
    project = res.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


async def _get_owned_valid_upload(upload_id: str, user: User, db: AsyncSession) -> Upload:
    res = await db.execute(
        select(Upload).where(Upload.id == upload_id, Upload.owner_id == user.id)
    )
    upload = res.scalar_one_or_none()
    if not upload:
        raise HTTPException(status_code=404, detail="Uploaded ZIP archive not found")
    if upload.validation_status != "valid":
        errs = upload.validation_errors or ["ZIP archive validation failed."]
        raise HTTPException(status_code=400, detail="; ".join(errs))
    if not upload.stored_path or not os.path.exists(upload.stored_path):
        raise HTTPException(status_code=400, detail="Uploaded ZIP archive file is no longer present on disk.")
    return upload


@router.post("/analyze-and-create", response_model=AnalyzeAndCreateProjectResponse)
async def analyze_and_create_project(
    data: AnalyzeAndCreateProjectRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target_url = (data.target_url or "").strip() or None
    upload = await _get_owned_valid_upload(data.upload_id, current_user, db) if data.upload_id else None
    if not upload and not target_url:
        raise HTTPException(422, "Provide a source ZIP or running URL.")
    if target_url:
        url_check = await validate_url(target_url, allow_local=True)
        if not url_check["valid"]:
            raise HTTPException(400, url_check["reason"])

    # 3. Execute local static + read-only Playwright analysis (0 AI calls)
    try:
        report_data = await run_local_project_analysis(
            zip_path=upload.stored_path if upload else None,
            zip_filename=upload.original_filename if upload else None,
            target_url=target_url,
            project_name_override=data.name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    overview = report_data.get("overview", {})
    match_val = report_data.get("match_validation", {})

    # Check live reachability — report clearly if local app is not running
    if target_url and not overview.get("live_reachable"):
        runtime_lims = report_data.get("analysis_limitations", {}).get("runtime_limitations") or []
        reason = runtime_lims[0] if runtime_lims else "Application did not respond."
        raise HTTPException(
            status_code=422,
            detail=(
                f"Running application unreachable at {data.target_url}: {reason} "
                "Please ensure your local application server is running and accessible from TestSphere."
            ),
        )

    match_obj = ZipUrlMatchValidation(**match_val)

    # Enforce strict anti-auto-approve policy on weak / contradictory / undetermined matches
    if upload and target_url and not match_obj.approved and not data.force_create:
        return AnalyzeAndCreateProjectResponse(
            created=False,
            requires_confirmation=True,
            project=None,
            analysis=None,
            match_validation=match_obj,
            preview_analysis={
                "overview": overview,
                "pages_and_routes": report_data.get("pages_and_routes", {}),
                "analysis_limitations": report_data.get("analysis_limitations", {}),
            },
        )

    # 4. Persist Project + ProjectAnalysis + downloadable artifacts
    project = Project(
        owner_id=current_user.id,
        name=data.name.strip(),
        description=data.description,
        project_type=ProjectType.LOCAL_URL if target_url else ProjectType.ZIP_UPLOAD,
        target_url=target_url,
        upload_id=upload.id if upload else None,
        framework=overview.get("framework_summary") or (upload.framework if upload else None),
        package_manager=overview.get("package_manager") or (upload.package_manager if upload else None),
    )
    db.add(project)
    await db.flush()

    analysis_id = new_uuid()
    report_paths = await generate_and_save_analysis_reports(
        project_id=project.id,
        analysis_id=analysis_id,
        report_data=report_data,
    )

    analysis = ProjectAnalysis(
        id=analysis_id,
        project_id=project.id,
        upload_id=upload.id if upload else None,
        target_url=target_url,
        status="completed",
        match_status=match_obj.match_status,
        match_confidence=match_obj.confidence,
        summary=match_obj.summary,
        analysis_data=report_data,
        report_html_path=report_paths.get("html"),
        report_pdf_path=report_paths.get("pdf"),
        report_json_path=report_paths.get("json"),
    )
    db.add(analysis)
    await db.flush()

    return AnalyzeAndCreateProjectResponse(
        created=True,
        requires_confirmation=False,
        project=ProjectOut.model_validate(project),
        analysis=_serialize_analysis(analysis),
        match_validation=match_obj,
        preview_analysis=None,
    )


@router.post("/{project_id}/analyze", response_model=ProjectAnalysisOut)
async def reanalyze_project(
    project_id: str,
    data: AnalyzeExistingProjectRequest = AnalyzeExistingProjectRequest(),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    project = await _get_owned_project(project_id, current_user, db)
    upload_id = data.upload_id or project.upload_id
    target_url = (data.target_url or project.target_url or "").strip()

    if not upload_id and not target_url:
        raise HTTPException(422, "Provide a source ZIP or running URL.")
    upload = await _get_owned_valid_upload(upload_id, current_user, db) if upload_id else None
    target_url = target_url or None
    if target_url:
        url_check = await validate_url(target_url, allow_local=True)
        if not url_check["valid"]:
            raise HTTPException(400, url_check["reason"])

    try:
        report_data = await run_local_project_analysis(
            zip_path=upload.stored_path if upload else None,
            zip_filename=upload.original_filename if upload else None,
            target_url=target_url,
            project_name_override=project.name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    overview = report_data.get("overview", {})
    if target_url and not overview.get("live_reachable"):
        runtime_lims = report_data.get("analysis_limitations", {}).get("runtime_limitations") or []
        reason = runtime_lims[0] if runtime_lims else "Application did not respond."
        raise HTTPException(
            status_code=422,
            detail=f"Running application unreachable at {target_url}: {reason}",
        )

    match_val = report_data.get("match_validation", {})
    analysis_id = new_uuid()
    report_paths = await generate_and_save_analysis_reports(
        project_id=project.id,
        analysis_id=analysis_id,
        report_data=report_data,
    )

    project.upload_id = upload.id if upload else None
    project.target_url = target_url
    if target_url and project.project_type == ProjectType.ZIP_UPLOAD:
        project.project_type = ProjectType.LOCAL_URL
    project.framework = overview.get("framework_summary") or project.framework
    project.package_manager = overview.get("package_manager") or project.package_manager

    analysis = ProjectAnalysis(
        id=analysis_id,
        project_id=project.id,
        upload_id=upload.id if upload else None,
        target_url=target_url,
        status="completed",
        match_status=match_val.get("match_status", "unable_to_determine"),
        match_confidence=int(match_val.get("confidence", 0)),
        summary=match_val.get("summary"),
        analysis_data=report_data,
        report_html_path=report_paths.get("html"),
        report_pdf_path=report_paths.get("pdf"),
        report_json_path=report_paths.get("json"),
    )
    db.add(analysis)
    await db.flush()
    return _serialize_analysis(analysis)


@router.get("/{project_id}/analysis/history", response_model=list[ProjectAnalysisHistoryItem])
async def list_project_analysis_history(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_project(project_id, current_user, db)
    res = await db.execute(
        select(ProjectAnalysis)
        .where(ProjectAnalysis.project_id == project_id)
        .order_by(desc(ProjectAnalysis.created_at))
        .limit(20)
    )
    items = []
    for a in res.scalars().all():
        meta = (a.analysis_data or {}).get("metadata") or {}
        items.append(ProjectAnalysisHistoryItem(
            id=a.id,
            project_id=a.project_id,
            target_url=a.target_url,
            status=a.status,
            match_status=a.match_status,
            match_confidence=a.match_confidence,
            analysis_version=meta.get("schema_version") or meta.get("analyzer_version"),
            summary=a.summary,
            created_at=a.created_at,
        ))
    return items


@router.get("/{project_id}/analysis", response_model=ProjectAnalysisOut)
async def get_latest_project_analysis(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_project(project_id, current_user, db)
    res = await db.execute(
        select(ProjectAnalysis)
        .where(ProjectAnalysis.project_id == project_id)
        .order_by(desc(ProjectAnalysis.created_at))
        .limit(1)
    )
    analysis = res.scalar_one_or_none()
    if not analysis:
        raise HTTPException(status_code=404, detail="No project analysis found for this project.")
    return _serialize_analysis(analysis)


@router.get("/{project_id}/analysis/history", response_model=list[ProjectAnalysisHistoryItem])
async def list_project_analysis_history(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_project(project_id, current_user, db)
    res = await db.execute(
        select(ProjectAnalysis)
        .where(ProjectAnalysis.project_id == project_id)
        .order_by(desc(ProjectAnalysis.created_at))
        .limit(20)
    )
    items = []
    for a in res.scalars().all():
        meta = (a.analysis_data or {}).get("metadata") or {}
        items.append(ProjectAnalysisHistoryItem(
            id=a.id,
            project_id=a.project_id,
            target_url=a.target_url,
            status=a.status,
            match_status=a.match_status,
            match_confidence=a.match_confidence,
            analysis_version=meta.get("schema_version") or meta.get("analyzer_version"),
            summary=a.summary,
            created_at=a.created_at,
        ))
    return items


@router.get("/{project_id}/analysis/download/{fmt}")
async def download_project_analysis_report(
    project_id: str,
    fmt: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fmt_clean = (fmt or "").strip().lower()
    if fmt_clean not in ("html", "pdf", "json"):
        raise HTTPException(status_code=400, detail="Unsupported report format. Use 'html', 'pdf', or 'json'.")

    project = await _get_owned_project(project_id, current_user, db)
    res = await db.execute(
        select(ProjectAnalysis)
        .where(ProjectAnalysis.project_id == project_id)
        .order_by(desc(ProjectAnalysis.created_at))
        .limit(1)
    )
    analysis = res.scalar_one_or_none()
    if not analysis:
        raise HTTPException(status_code=404, detail="No project analysis found for this project.")

    path_map = {
        "html": (analysis.report_html_path, "text/html; charset=utf-8", "html"),
        "pdf": (analysis.report_pdf_path, "application/pdf", "pdf"),
        "json": (analysis.report_json_path, "application/json", "json"),
    }
    raw_path, media_type, ext = path_map[fmt_clean]
    if not raw_path or not os.path.exists(raw_path):
        raise HTTPException(status_code=404, detail=f"{fmt_clean.upper()} report file is not available.")

    artifact_root = Path(settings.ARTIFACT_DIR).resolve()
    resolved = Path(raw_path).resolve()
    try:
        resolved.relative_to(artifact_root)
    except ValueError:
        raise HTTPException(status_code=403, detail="Access denied")

    safe_slug = "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in (project.name or "project").lower()).strip("-") or "project"
    return FileResponse(
        path=str(resolved),
        media_type=media_type,
        filename=f"{safe_slug}-analysis-report.{ext}",
    )
