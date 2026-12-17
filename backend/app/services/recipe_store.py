"""Store the source transcript alongside the artifact, outside the REST contract."""

from ..models.schemas import RecipeArtifact
from . import dynamo_service as db, s3_service as s3
from .transcribe_service import TranscriptSegment


class StoredRecipe(RecipeArtifact):
    transcript_segments: list[TranscriptSegment] = []
    prep_time_min: int | None = None
    cook_time_min: int | None = None


def save(recipe: RecipeArtifact, segments: list[TranscriptSegment], *, demo: bool = False) -> None:
    key = f"recipes/{recipe.job_id}.json"
    data = recipe.model_dump(mode="json")
    data["transcript_segments"] = segments
    if not demo:
        for cue in data["cues"]:
            for frame in cue["frames"]:
                frame["presigned_url"] = None
    s3.upload_json(data, key)
    db.save_recipe_pointer(recipe, key)


def load(job_id: str) -> tuple[StoredRecipe, str, str]:
    job = db.get_job(job_id)
    if not job:
        raise KeyError("Job not found")
    if not job.get("recipe_ready"):
        raise LookupError("Recipe is not ready")
    key = job["recipe_s3_key"]
    data, etag = s3.download_version(key)
    return StoredRecipe.model_validate(data), key, etag


def refresh_urls(recipe: RecipeArtifact) -> None:
    def url(key: str, current: str | None) -> str | None:
        if current and current.startswith("data:image/svg+xml,"):
            return current
        return s3.generate_presigned_url(key) if key else None

    recipe.video_presigned_url = url(recipe.video_s3_key, None)
    for cue in recipe.cues:
        for frame in cue.frames:
            frame.presigned_url = url(frame.s3_key, frame.presigned_url)
    for step in recipe.steps:
        card = step.checkpoint
        if card:
            card.frame_presigned_url = url(card.frame_s3_key, card.frame_presigned_url)
