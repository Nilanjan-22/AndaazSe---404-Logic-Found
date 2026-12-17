import asyncio
import re
from fractions import Fraction

from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..agents.cook_along_agent import CookAlongAgent
from ..models.schemas import AndaazCue, AskResponse, ConfidenceLevel, RecipeArtifact, RecipeSummary
from ..services import dynamo_service as db, recipe_store, s3_service as s3

router = APIRouter(prefix="/api/recipes")


class OverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    override_value: str = Field(min_length=1, max_length=500)
    confirmed: bool = True


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    current_step: int = Field(ge=1)


def _load(job_id: str) -> tuple[recipe_store.StoredRecipe, str, str]:
    try:
        return recipe_store.load(job_id)
    except KeyError as exc:
        raise HTTPException(404, "Recipe not found.") from exc
    except LookupError as exc:
        raise HTTPException(409, "Recipe is not ready.") from exc


@router.get("")
def list_recipes() -> list[RecipeSummary]:
    return db.list_recipes()


@router.get("/{job_id}")
def get_recipe(job_id: str) -> RecipeArtifact:
    recipe, _, _ = _load(job_id)
    recipe_store.refresh_urls(recipe)
    return recipe


def _measurement(value: str) -> tuple[float | None, str | None]:
    match = re.fullmatch(r"(\d{1,8}(?:\.\d+|/[1-9]\d*)?)\s*([a-zA-Z]+)?", value)
    if not match:
        return None, None
    return float(Fraction(match[1])), match[2]


@router.patch("/{job_id}/cues/{cue_id}")
def override_cue(job_id: str, cue_id: str, body: OverrideRequest) -> AndaazCue:
    recipe, key, etag = _load(job_id)
    cue = next((c for c in recipe.cues if c.cue_id == cue_id), None)
    if not cue:
        raise HTTPException(404, "Cue not found.")
    cue.user_override_value = body.override_value
    cue.user_confirmed = body.confirmed
    if body.confirmed:
        cue.confidence = ConfidenceLevel.HIGH
        cue.uncertainty_reason = None
        cue.calibrated_value = body.override_value
        cue.numeric_amount, cue.numeric_unit = _measurement(body.override_value)
        for ingredient in recipe.ingredients:
            if ingredient.cue_id == cue_id:
                ingredient.calibrated_quantity = body.override_value
                ingredient.base_amount, ingredient.unit = cue.numeric_amount, cue.numeric_unit
                ingredient.confidence = cue.confidence
    try:
        s3.replace_json(recipe, key, etag)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] in {409, 412}:
            raise HTTPException(409, "Recipe changed. Refresh before confirming again.") from exc
        raise
    db.save_recipe_pointer(recipe, key)
    recipe_store.refresh_urls(recipe)
    return cue


@router.post("/{job_id}/ask")
async def ask(job_id: str, body: AskRequest) -> AskResponse:
    recipe, _, _ = await asyncio.to_thread(_load, job_id)
    if not any(s.step_number == body.current_step for s in recipe.steps):
        raise HTTPException(422, "Choose an existing recipe step.")
    try:
        return await CookAlongAgent().ask(recipe, body.question, body.current_step, recipe.transcript_segments)
    except Exception as exc:
        raise HTTPException(502, "Cook-along could not answer. Check model access and retry.") from exc
