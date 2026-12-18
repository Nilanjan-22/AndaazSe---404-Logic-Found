import asyncio
import logging
import re
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from botocore.exceptions import ClientError

from ..agents.cue_extractor_agent import CueExtractorAgent, supplement_scenes
from ..agents.english import phonetic_ingredient_key
from ..agents.measurements import ingredient_key
from ..agents.recipe_architect_agent import RecipeArchitectAgent
from ..agents.vision_calibrator_agent import Burst, VisionCalibratorAgent, prepare_burst, save_subtitle_evidence
from ..config import settings
from ..diagnostics import log_failure
from ..models.schemas import AndaazCue, CandidateCue, CueCategory, JobStage, RecipeArtifact
from . import dynamo_service as db, recipe_store, s3_service as s3
from . import transcribe_service as transcribe, video_service as video
from .video_processor import extract_dense_sweep, extract_subtitle_sweep

logger = logging.getLogger(__name__)
DEMO_FILE = Path(__file__).resolve().parents[2] / "sample_data" / "gajar-halwa.json"
SHORT_CLIP_SECONDS = 90.0


def fallback_targets(recipe: RecipeArtifact) -> list[str]:
    core = {}
    for item in recipe.ingredients:
        key = ingredient_key(item.name)
        if (key in {"salt", "water", "ice", "ice cubes", "coriander leaves"}
                or re.search(r"\bgarnish(?:ing)?\b|^(?:fresh|chopped|fresh chopped) coriander leaves$", key)):
            continue
        core[phonetic_ingredient_key(item.name)] = item
    missing = [i.name for i in core.values() if not i.base_amount
               or i.calibrated_quantity.strip().casefold() in {"as needed", "to taste"}]
    if not core or (len(missing) < 3 and len(missing) / len(core) < 0.4):
        return []
    return missing


def mention_spans(
    targets: list[str], candidates: list[CandidateCue], words: list[dict[str, Any]],
    segments: list[transcribe.TranscriptSegment],
) -> list[tuple[float, float]]:
    """Prefer exact word bounds near the extracted action, then translated segment bounds."""
    anchors = {phonetic_ingredient_key(c.ingredient_or_target): c.timestamp_sec for c in candidates}
    timed = [
        (token.strip(".,!?।"), float(w["start_time"]), float(w["end_time"]))
        for w in words if w.get("alternatives") and "start_time" in w and "end_time" in w
        for token in w["alternatives"][0]["content"].casefold().split()
    ]
    has_words = bool(timed)
    if not timed:
        timed = [(token.strip(".,!?।"), s["start"], s["end"])
                 for s in segments for token in s["text"].casefold().split()]
    matches: dict[str, list[tuple[float, float]]] = {phonetic_ingredient_key(t): [] for t in targets}
    longest = max([4, *(len(key.split()) for key in matches)])
    for i, (_, start, _) in enumerate(timed):
        phrase = []
        previous_end = start
        for token, word_start, end in timed[i:i + longest]:
            if word_start - previous_end > 1:
                break
            previous_end = end
            phrase.append(token)
            key = phonetic_ingredient_key(" ".join(phrase))
            if key in matches:
                matches[key].append((start, end))
    spans = []
    for key, hits in matches.items():
        anchor = anchors.get(key)
        if hits:
            spans.append(min(hits, key=lambda span: abs(span[0] - anchor)) if anchor is not None else hits[0])
            continue
        if anchor is None:
            continue
        for segment in segments:
            if segment["start"] <= anchor <= segment["end"]:
                start = anchor if has_words else segment["start"]
                spans.append((start, segment["end"]))
                break
    return spans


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
        reason = f"Choose a readable MP4 or MOV video no longer than {settings.MAX_VIDEO_DURATION_SEC / 60:g} minutes"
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
        if duration > settings.MAX_VIDEO_DURATION_SEC:
            raise ValueError(f"The video exceeds the {settings.MAX_VIDEO_DURATION_SEC}-second limit.")
        video_key = f"uploads/{job_id}{path.suffix}"
        uri = await asyncio.to_thread(s3.upload_file, path, video_key)
        await advance(JobStage.TRANSCRIBING, 15, "Aligning Hindi and English speech")
        if path.suffix.lower() == ".mov":
            await asyncio.to_thread(video.extract_audio, path, audio)
            uri = await asyncio.to_thread(s3.upload_file, audio, f"uploads/{job_id}.flac", "audio/flac")
        name = await asyncio.to_thread(transcribe.start_job, job_id, uri)
        transcript = await asyncio.to_thread(transcribe.wait_for_completion, name)
        segments, languages = transcribe.parse_transcript_segments(transcript)

        short_clip = duration <= SHORT_CLIP_SECONDS
        subtitles: list[AndaazCue] = []
        first_limit = min(12, settings.MAX_CUES)
        if short_clip:
            await advance(JobStage.DETECTING_CUES, 35, "Pass 0: reading ingredient measurements on screen")
            sweep = await asyncio.to_thread(extract_subtitle_sweep, path, duration)
            subtitles = await VisionCalibratorAgent().scan_subtitle_ingredients(sweep)
            await asyncio.to_thread(save_subtitle_evidence, job_id, subtitles, sweep)
            first_limit = min(first_limit, (36 - len(sweep)) // 3)
            del sweep
        else:
            await advance(JobStage.DETECTING_CUES, 35, "Pass 1: locating spoken cues and doneness changes")
        locked = {phonetic_ingredient_key(c.ingredient_or_target) for c in subtitles}
        summary = (f"Pass 0 subtitles locked {len(locked)} ingredients -> Pass 1" if short_clip
                   else "Long video: Pass 1 only")
        logger.info("Job %s: %s", job_id, summary)
        words = transcript.get("results", transcript).get("items", [])
        extractor = CueExtractorAgent()
        candidates = await extractor.extract(
            segments, dish_hint, max_cues=first_limit, word_items=words, mode="standard", locked_ingredients=locked,
        )
        candidates = [
            c for c in candidates if 0 <= c.timestamp_sec <= duration and (
                c.category != CueCategory.QUANTITY or phonetic_ingredient_key(c.ingredient_or_target) not in locked
            )
        ][:first_limit]
        if short_clip and not subtitles:
            candidates = await asyncio.to_thread(supplement_scenes, candidates, path, duration, first_limit)
        semaphore = asyncio.Semaphore(3)

        async def prepare(cue: CandidateCue) -> Burst:
            async with semaphore:
                cue.wide_burst = False  # Pass 1 always uses the three-frame burst.
                return await asyncio.to_thread(prepare_burst, job_id, path, cue)

        async def calibrate(burst: Burst) -> AndaazCue:
            async with semaphore:
                return await VisionCalibratorAgent().calibrate(burst, segments, dish_hint)

        async def process(batch: list[CandidateCue]) -> list[AndaazCue]:
            await advance(JobStage.EXTRACTING_FRAMES, 45,
                          f"Extracting {len(batch)} new frame bursts")
            # Let all active FFmpeg readers close before cleanup, including on failure.
            results = await asyncio.gather(*(prepare(cue) for cue in batch), return_exceptions=True)
            bursts = []
            for result in results:
                if isinstance(result, BaseException):
                    raise result
                bursts.append(result)
            await advance(JobStage.CALIBRATING_VISION, 65,
                          "Reading subtitles and comparing gestures and pan texture")
            tasks = [asyncio.create_task(calibrate(b)) for b in bursts]
            try:
                return await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

        async def synthesize(batch: list[AndaazCue]) -> RecipeArtifact:
            return await RecipeArchitectAgent().synthesize(
                job_id, video_key, duration, segments, languages, batch, dish_hint, cook_name,
            )

        standard = await process(candidates) if candidates else []
        cues = sorted([*subtitles, *standard], key=lambda c: c.timestamp_sec)
        await advance(JobStage.SYNTHESIZING_RECIPE, 85, "Writing steps and visual checkpoints")
        recipe = await synthesize(cues)
        targets = []
        if short_clip:
            targets = [name for name in fallback_targets(recipe) if phonetic_ingredient_key(name) not in locked]
            summary += " -> Pass 2 triggered" if targets else " -> Pass 2 skipped"
        logger.info("Job %s: %s", job_id, summary)
        if targets:
            message = f"Short-video fallback triggered for {len(targets)} unresolved core ingredients"
            logger.info("Job %s: %s", job_id, message)
            await advance(JobStage.DETECTING_CUES, 88, message)
            extra = await extractor.extract(
                segments, dish_hint, max_cues=settings.MAX_CUES, word_items=words,
                mode="short_fallback", unresolved_ingredients=targets, locked_ingredients=locked,
            )
            spans = mention_spans(targets, extra, words, segments)
            await advance(JobStage.EXTRACTING_FRAMES, 90, "Sampling unresolved additions every half second")
            dense = await asyncio.to_thread(extract_dense_sweep, path, duration, spans)
            await advance(JobStage.CALIBRATING_VISION, 93, f"Checking {len(dense)} frames for rapid captions")
            new_cues = await VisionCalibratorAgent().scan_subtitle_ingredients(dense, target_ingredients=targets)
            await asyncio.to_thread(save_subtitle_evidence, job_id, new_cues, dense, prefix="dense")
            logger.info("Job %s: Pass 2 found evidence for %d/%d targets in %d frames",
                        job_id, len(new_cues), len(targets), len(dense))
            merged = sorted([*cues, *new_cues], key=lambda c: c.timestamp_sec)
            await advance(JobStage.SYNTHESIZING_RECIPE, 97, "Finalizing recipe after checking unresolved additions")
            draft = recipe
            recipe = await synthesize(merged)
            # Preserve draft ingredients omitted from the second response and earlier resolved amounts.
            final = {phonetic_ingredient_key(item.name): item for item in recipe.ingredients}
            for item in draft.ingredients:
                key = phonetic_ingredient_key(item.name)
                if key not in final or (item.base_amount and not final[key].base_amount):
                    final[key] = item
            recipe.ingredients = list(final.values())
        recipe.transcript = await RecipeArchitectAgent().translate_transcript(
            transcribe.source_segments(transcript, segments)
        )
        await asyncio.to_thread(recipe_store.save, recipe)
        await advance(JobStage.COMPLETED, 100, f"{summary}. Recipe ready")
    except Exception as exc:
        message = failure_message(stage, exc)
        log_failure(logger, job_id, stage.value, exc)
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
        recipe_store.save(recipe, demo=True)
        db.update_stage(recipe.job_id, JobStage.COMPLETED, 100, "Loaded illustrated Halwa demo",
                        round((perf_counter() - started) * 1000))
    except Exception as exc:
        log_failure(logger, recipe.job_id, "DEMO", exc)
        db.update_stage(recipe.job_id, JobStage.FAILED, 0, "Could not save the Halwa demo",
                        round((perf_counter() - started) * 1000))
        raise
    return {"job_id": recipe.job_id, "stage": JobStage.COMPLETED}
