import asyncio
import logging
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from botocore.exceptions import ClientError

from ..agents.cue_extractor_agent import CueExtractorAgent, supplement_scenes
from ..agents.recipe_architect_agent import RecipeArchitectAgent
from ..agents.vision_calibrator_agent import Burst, VisionCalibratorAgent, prepare_burst
from ..config import settings
from ..models.schemas import AndaazCue, JobStage, RecipeArtifact
from . import dynamo_service as db, recipe_store, s3_service as s3
from . import transcribe_service as transcribe, video_service as video

logger = logging.getLogger(__name__)
DEMO_FILE = Path(__file__).resolve().parents[2] / "sample_data" / "gajar-halwa.json"


def media_path(job_id: str, suffix: str) -> Path:
    folder = Path(settings.TMP_MEDIA_DIR).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{job_id}{suffix}"


def cleanup(path: Path) -> None:
    if path.resolve().parent != Path(settings.TMP_MEDIA_DIR).resolve():
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Unable to remove temporary upload %s", path.name)


def failure_message(stage: JobStage, exc: Exception) -> str:
    if isinstance(exc, ClientError):
        reason = exc.response["Error"]["Code"]
    elif isinstance(exc, TimeoutError):
        reason = "Operation timed out"
    elif isinstance(exc, FileNotFoundError):
        reason = "Check the source video and FFmpeg installation"
    elif stage == JobStage.UPLOADING and isinstance(exc, (ValueError, RuntimeError)):
        reason = "Choose a readable MP4 or MOV video no longer than five minutes"
    elif stage == JobStage.TRANSCRIBING and isinstance(exc, RuntimeError):
        reason = "Check for a decodable audio track and Transcribe access to the S3 object"
    elif stage in {JobStage.CALIBRATING_VISION, JobStage.SYNTHESIZING_RECIPE, JobStage.DETECTING_CUES}:
        reason = f"Check {settings.MODEL_PROVIDER} access and model output ({type(exc).__name__})"
    else:
        reason = f"{type(exc).__name__}. Check media format and AWS access"
    return f"{stage.value} failed. {reason}"


async def run_pipeline_job(
    job_id: str, local_video_path: str | Path, dish_hint: str | None = None,
    cook_name: str | None = None, *, source_key: str | None = None,
) -> None:
    path = Path(local_video_path)
    stage = JobStage.QUEUED
    started = perf_counter()
    progress = 0
    audio = path.with_suffix(".flac")

    async def advance(next_stage: JobStage, percent: int, message: str) -> None:
        nonlocal stage, started, progress
        # Each transition records elapsed milliseconds since the preceding transition.
        elapsed = round((perf_counter() - started) * 1000)
        stage, progress = next_stage, percent
        await asyncio.to_thread(db.update_stage, job_id, stage, percent, message, elapsed)
        started = perf_counter()

    try:
        await advance(JobStage.UPLOADING, 5, "Preparing the cooking video")
        if source_key:
            await asyncio.to_thread(s3.download_file, source_key, path)
        duration = await asyncio.to_thread(video.get_video_duration, path)
        if duration > 300:
            raise ValueError("The video exceeds the five-minute limit.")
        video_key = f"uploads/{job_id}{path.suffix}"
        uri = await asyncio.to_thread(s3.upload_file, path, video_key)
        await advance(JobStage.TRANSCRIBING, 15, "Aligning Hindi and English speech")
        if path.suffix.lower() == ".mov":
            await asyncio.to_thread(video.extract_audio, path, audio)
            uri = await asyncio.to_thread(s3.upload_file, audio, f"uploads/{job_id}.flac", "audio/flac")
        name = await asyncio.to_thread(transcribe.start_job, job_id, uri)
        transcript = await asyncio.to_thread(transcribe.wait_for_completion, name)
        segments, languages = transcribe.parse_transcript_segments(transcript)

        await advance(JobStage.DETECTING_CUES, 35, "Finding phrases that need visual context")
        candidates = await CueExtractorAgent().extract(segments, dish_hint)
        candidates = await asyncio.to_thread(supplement_scenes, candidates, path, duration)
        await advance(JobStage.EXTRACTING_FRAMES, 45, f"Extracting {len(candidates)} frame bursts")
        bursts = [await asyncio.to_thread(prepare_burst, job_id, path, cue) for cue in candidates]

        await advance(JobStage.CALIBRATING_VISION, 65, "Comparing gestures and pan texture")
        semaphore = asyncio.Semaphore(4)

        async def calibrate(burst: Burst) -> AndaazCue:
            async with semaphore:
                return await VisionCalibratorAgent().calibrate(burst, segments, dish_hint)

        tasks = [asyncio.create_task(calibrate(b)) for b in bursts]
        try:
            cues = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        await advance(JobStage.SYNTHESIZING_RECIPE, 85, "Writing steps and visual checkpoints")
        recipe = await RecipeArchitectAgent().synthesize(
            job_id, video_key, duration, segments, languages, cues, dish_hint, cook_name,
        )
        await asyncio.to_thread(recipe_store.save, recipe, segments)
        await advance(JobStage.COMPLETED, 100, "Recipe ready")
    except Exception as exc:
        message = failure_message(stage, exc)
        logger.error("Job %s: %s", job_id, message)
        await asyncio.to_thread(
            db.update_stage, job_id, JobStage.FAILED, progress, message,
            round((perf_counter() - started) * 1000), message,
        )
    finally:
        cleanup(path)
        if path.suffix.lower() == ".mov":
            cleanup(audio)


def start_demo_job(live_rerun: bool = False) -> dict[str, str]:
    started = perf_counter()
    recipe = RecipeArtifact.model_validate_json(DEMO_FILE.read_bytes())
    recipe.job_id = uuid4().hex
    db.create_job(recipe.job_id, recipe.subtitle)
    if live_rerun:
        return {"job_id": recipe.job_id, "stage": JobStage.QUEUED}
    try:
        # The checked-in sample has inline illustrations, with no bundled MP4.
        recipe.video_s3_key = ""
        recipe_store.save(recipe, [], demo=True)
        db.update_stage(recipe.job_id, JobStage.COMPLETED, 100, "Loaded illustrated Halwa demo",
                        round((perf_counter() - started) * 1000))
    except Exception:
        db.update_stage(recipe.job_id, JobStage.FAILED, 0, "Could not save the Halwa demo",
                        round((perf_counter() - started) * 1000))
        raise
    return {"job_id": recipe.job_id, "stage": JobStage.COMPLETED}
