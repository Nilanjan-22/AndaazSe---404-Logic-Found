import shutil
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..models.schemas import JobStage, JobStatusResponse
from ..services import dynamo_service as db
from ..services.orchestrator import cleanup, media_path, run_pipeline_job, start_demo_job

router = APIRouter(prefix="/api/jobs")


class DemoRequest(BaseModel):
    sample_id: Literal["gajar-halwa"] = "gajar-halwa"
    live_rerun: bool = False


class JobResponse(BaseModel):
    job_id: str
    stage: JobStage


@router.post("/upload", status_code=202)
def upload(
    background: BackgroundTasks, file: UploadFile,
    dish_hint: str | None = Form(None, max_length=200),
    cook_name: str | None = Form(None, max_length=100),
) -> JobResponse:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".mp4", ".mov"}:
        raise HTTPException(415, "Choose an MP4 or MOV video.")
    job_id = uuid4().hex
    path = media_path(job_id, suffix)
    try:
        with path.open("xb") as output:
            shutil.copyfileobj(file.file, output, length=1024 * 1024)
        if path.stat().st_size == 0:
            raise HTTPException(400, "The uploaded video is empty.")
        title = " · ".join(filter(None, [cook_name, dish_hint or file.filename]))
        db.create_job(job_id, title)
        background.add_task(run_pipeline_job, job_id, path, dish_hint, cook_name)
    except Exception:
        cleanup(path)
        raise
    return JobResponse(job_id=job_id, stage=JobStage.QUEUED)


@router.post("/demo")
def demo(background: BackgroundTasks, body: DemoRequest = DemoRequest()) -> JobResponse:
    job = JobResponse.model_validate(start_demo_job(body.live_rerun))
    if body.live_rerun:
        background.add_task(
            run_pipeline_job, job.job_id, media_path(job.job_id, ".mp4"),
            "Gajar Ka Halwa", "Dadi", source_key="uploads/demo-gajar-halwa.mp4",
        )
    return job


@router.get("/{job_id}/status")
def status(job_id: str) -> JobStatusResponse:
    result = db.get_job_status(job_id)
    if result is None:
        raise HTTPException(404, "Job not found.")
    return result
