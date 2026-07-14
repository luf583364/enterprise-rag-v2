"""REST polling API for on-demand report jobs and immutable snapshots."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from app.api.auth import resolve_role
from app.application.container import Container, get_container
from app.domain.reporting.snapshot import ReportJob, ReportRequest, ReportSnapshot

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.post("/generate", response_model=ReportJob, status_code=status.HTTP_202_ACCEPTED)
def generate_report(
    request: ReportRequest,
    background_tasks: BackgroundTasks,
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
) -> ReportJob:
    secured_request = request.model_copy(update={"requested_by_role": role})
    job = container.report_service.create_job(secured_request)
    background_tasks.add_task(container.report_service.run_job, job.job_id)
    return job


@router.get("/jobs/{job_id}", response_model=ReportJob)
def get_report_job(
    job_id: str,
    container: Container = Depends(get_container),
) -> ReportJob:
    try:
        return container.report_service.get_job(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report job not found") from exc


@router.get("/{report_id}", response_model=ReportSnapshot)
def get_report(
    report_id: str,
    container: Container = Depends(get_container),
) -> ReportSnapshot:
    try:
        return container.report_service.get_report(report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc


@router.get("", response_model=list[ReportSnapshot])
def list_reports(
    report_type: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> list[ReportSnapshot]:
    return container.report_service.list_reports(report_type)
