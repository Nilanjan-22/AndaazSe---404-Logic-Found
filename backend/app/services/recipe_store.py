"""Persistence and synchronized updates for recipe artifacts."""
import re
from fractions import Fraction

from ..agents.english import display_measure, english, unit_name
from ..agents.measurements import amount_and_unit, ingredient_key
from ..models.schemas import ConfidenceLevel, CueCategory, RecipeArtifact
from . import dynamo_service as db, s3_service as s3


class StoredRecipe(RecipeArtifact):
    prep_time_min: int | None = None
    cook_time_min: int | None = None


def save(recipe: RecipeArtifact, *, demo: bool = False) -> None:
    key = f"recipes/{recipe.job_id}.json"
    data = recipe.model_dump(mode="json")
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
    if not data.get("transcript") and data.get("transcript_segments"):
        # Old jobs have only source audio text. Keep it out of the translated view.
        data["transcript"] = [
            {"start": s["start"], "end": s["end"], "original_text": s["text"],
             "text": s.get("translated_text") or "", "translated_text": s.get("translated_text")}
            for s in data["transcript_segments"]
        ]
    return StoredRecipe.model_validate(data), key, etag


def _parse_amount(value: str) -> tuple[float | None, str | None]:
    amount, unit = amount_and_unit(value)
    if amount is not None:
        return amount, unit
    match = re.fullmatch(r"((?:\d+\s+)?\d+/\d+|\d*\.?\d+)\s*([a-zA-Z]+)?", value)
    if not match:
        return None, None
    try:
        return sum(float(Fraction(n)) for n in match[1].split()), unit_name(match[2] or "whole")
    except ZeroDivisionError as exc:
        raise ValueError("Use a nonzero denominator.") from exc


def apply_override(recipe: RecipeArtifact, cue_id: str, value: str, confirmed: bool) -> None:
    cue = next((c for c in recipe.cues if c.cue_id == cue_id), None)
    if not cue:
        raise KeyError(cue_id)
    quantity = cue.category == CueCategory.QUANTITY
    value = display_measure(value) if quantity else english(value)
    cue.user_override_value = value
    cue.user_confirmed = confirmed
    if not confirmed:
        return
    cue.confidence = ConfidenceLevel.HIGH
    cue.uncertainty_reason = None
    cue.calibrated_value = value
    if not quantity:
        return
    cue.numeric_amount, cue.numeric_unit = _parse_amount(value)
    matches = [i for i in recipe.ingredients if i.cue_id == cue_id]
    if not matches:
        target = ingredient_key(cue.target_ingredient or cue.ingredient_or_target)
        matches = [i for i in recipe.ingredients if ingredient_key(i.name) == target]
    for item in matches:
        item.cue_id = cue_id
        item.calibrated_quantity = value
        item.base_amount, item.unit = cue.numeric_amount, cue.numeric_unit
        item.confidence = cue.confidence

def apply_ingredient_override(
    recipe: RecipeArtifact, index: int, value: str, confirmed: bool = True,
) -> None:
    if index < 0 or index >= len(recipe.ingredients):
        raise IndexError(index)
    item = recipe.ingredients[index]
    value = display_measure(value)
    amount, unit = _parse_amount(value)
    item.calibrated_quantity = value
    item.base_amount, item.unit = amount, unit
    item.confidence = ConfidenceLevel.HIGH
    if item.cue_id:
        cue = next((c for c in recipe.cues if c.cue_id == item.cue_id), None)
        if cue and cue.category == CueCategory.QUANTITY:
            cue.user_override_value = value
            cue.user_confirmed = confirmed
            if confirmed:
                cue.confidence = ConfidenceLevel.HIGH
                cue.uncertainty_reason = None
                cue.calibrated_value = value
                cue.numeric_amount, cue.numeric_unit = amount, unit

def delete(job_id: str) -> bool:
    job = db.get_job(job_id)
    if not job or not job.get("recipe_ready"):
        return False
    # Retain the job record until cleanup succeeds so a failed deletion can be retried.
    s3.delete_recipe_objects(job_id)
    return db.delete_recipe_job(job_id)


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
