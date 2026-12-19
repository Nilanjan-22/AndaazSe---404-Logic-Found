import asyncio
import logging
from time import monotonic

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..agents.cook_along_agent import CookAlongAgent
from ..config import settings
from ..models.schemas import AskResponse, RecipeArtifact, RecipeSummary
from ..services import dynamo_service as db, recipe_store, s3_service as s3

router = APIRouter(prefix="/api/recipes")
logger = logging.getLogger("uvicorn.error.cook_along")
ASK_TIMEOUT_SECONDS = 35


class OverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    override_value: str = Field(min_length=1, max_length=500)
    confirmed: bool = True


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    current_step: int = Field(ge=1)


class DeleteResponse(BaseModel):
    deleted: bool
    job_id: str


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


@router.delete("/{job_id}")
def delete_recipe(job_id: str) -> DeleteResponse:
    try:
        deleted = recipe_store.delete(job_id)
    except (BotoCoreError, ClientError, OSError) as exc:
        logging.getLogger(__name__).exception("Recipe deletion failed for job %s", job_id)
        raise HTTPException(502, "Could not finish deleting the recipe. Please retry.") from exc
    if not deleted:
        raise HTTPException(404, "Recipe not found.")
    return DeleteResponse(deleted=True, job_id=job_id)


@router.patch("/{job_id}/cues/{cue_id}")
def override_cue(job_id: str, cue_id: str, body: OverrideRequest) -> RecipeArtifact:
    recipe, key, etag = _load(job_id)
    try:
        recipe_store.apply_override(recipe, cue_id, body.override_value, body.confirmed)
    except KeyError as exc:
        raise HTTPException(404, "Cue not found.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        s3.replace_json(recipe, key, etag)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] in {409, 412}:
            raise HTTPException(409, "Recipe changed. Refresh before confirming again.") from exc
        raise
    db.save_recipe_pointer(recipe, key)
    recipe_store.refresh_urls(recipe)
    return recipe

@router.patch("/{job_id}/ingredients/{index}")
def override_ingredient(job_id: str, index: int, body: OverrideRequest) -> RecipeArtifact:
    recipe, key, etag = _load(job_id)
    try:
        recipe_store.apply_ingredient_override(recipe, index, body.override_value, body.confirmed)
    except IndexError as exc:
        raise HTTPException(404, "Ingredient not found.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        s3.replace_json(recipe, key, etag)
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] in {409, 412}:
            raise HTTPException(409, "Recipe changed. Refresh before confirming again.") from exc
        raise
    db.save_recipe_pointer(recipe, key)
    recipe_store.refresh_urls(recipe)
    return recipe

@router.post("/{job_id}/ask")
async def ask(job_id: str, body: AskRequest) -> AskResponse:
    recipe, _, _ = await asyncio.to_thread(_load, job_id)
    if not any(s.step_number == body.current_step for s in recipe.steps):
        raise HTTPException(422, "Choose an existing recipe step.")
    started = monotonic()
    logger.info("Cook-Along started job=%s step=%s provider=%s", job_id, body.current_step, settings.MODEL_PROVIDER)
    try:
        # Bound the HTTP wait even if provider setup blocks the worker's event loop.
        async with asyncio.timeout(ASK_TIMEOUT_SECONDS):
            answer = await asyncio.to_thread(
                CookAlongAgent().ask_sync, recipe, body.question, body.current_step,
                [{k: v for k, v in row.items() if k != "original_text"} for row in recipe.transcript],
                ASK_TIMEOUT_SECONDS,
            )
    except TimeoutError as exc:
        logger.exception("Cook-Along timed out job=%s elapsed=%.2fs", job_id, monotonic() - started)
        raise HTTPException(504, "Cook-Along took too long to answer. Please try again.") from exc
    except Exception as exc:
        logger.exception("Cook-Along model failed job=%s elapsed=%.2fs", job_id, monotonic() - started)
        raise HTTPException(502, "Cook-Along could not get a model response. Please try again.") from exc
    logger.info("Cook-Along completed job=%s elapsed=%.2fs", job_id, monotonic() - started)
    return answer
