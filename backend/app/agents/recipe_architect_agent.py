from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from ..models.schemas import (
    AndaazCue, CalibratedIngredient, RecipeArtifact, RecipeStep, VisualCheckpoint,
)
from ..services.recipe_store import StoredRecipe
from ..services.transcribe_service import TranscriptSegment
from .bedrock_client import Agent, get_model
from .structured import generate


class CheckpointDraft(VisualCheckpoint):
    frame_s3_key: str = ""


class StepDraft(RecipeStep):
    model_config = ConfigDict(allow_inf_nan=False)
    checkpoint: CheckpointDraft | None = None


class RecipeDraft(BaseModel):
    title: str = Field(min_length=1)
    subtitle: str
    summary: str
    servings: int = Field(gt=0)
    prep_time_min: int = Field(ge=0)
    cook_time_min: int = Field(ge=0)
    difficulty_for_first_timer: str
    ingredients: list[CalibratedIngredient] = Field(min_length=1)
    steps: list[StepDraft] = Field(min_length=1)


class RecipeArchitectAgent:
    async def synthesize(
        self, job_id: str, video_s3_key: str, duration: float, segments: list[TranscriptSegment],
        languages: list[str], cues: list[AndaazCue], dish_hint: str | None, cook_name: str | None,
    ) -> RecipeArtifact:
        agent = Agent(
            model=get_model(), callback_handler=None,
            system_prompt=(
                "Create a beginner-friendly family recipe from the transcript and observations. "
                "Deduplicate ingredients, quote exact dadi_phrase, link cue_id for quantities only. "
                "Keep low confidence estimates explicit. Distinguish real cooking minutes from "
                "video seconds. Supply ordered non-overlapping steps within the video, heat, "
                "warm dadi tips, and visual checkpoints for critical changes. Include what to "
                "see, smell or hear and a rookie mistake warning. Use actual frame times for "
                "checkpoints. Leave media keys blank and URLs null. Never invent evidence."
            ),
        )
        draft = await generate(agent, RecipeDraft, {
            "dish_hint": dish_hint, "cook_name": cook_name, "duration_sec": duration,
            "transcript_segments": segments,
            "cues": [c.model_dump(mode="json", exclude={
                "frames": {"__all__": {"presigned_url", "s3_key"}}
            }) for c in cues],
        })
        by_id = {c.cue_id: c for c in cues}
        for item in draft.ingredients:
            source = by_id.get(item.cue_id or "")
            if not source:
                item.cue_id = None
            else:
                item.calibrated_quantity = source.calibrated_value
                item.base_amount, item.unit = source.numeric_amount, source.numeric_unit
                item.confidence = source.confidence
        steps = sorted(draft.steps, key=lambda step: step.start_sec)
        frames = [frame for cue in cues for frame in cue.frames]
        for index, step in enumerate(steps, 1):
            step.step_number = index
            step.start_sec = max(0.0, step.start_sec)
            step.end_sec = min(duration, step.end_sec)
            if index < len(steps):
                step.end_sec = min(step.end_sec, steps[index].start_sec)
            if step.end_sec <= step.start_sec:
                raise ValueError("Recipe step has no valid time range in this video.")
            step.linked_cue_ids = [key for key in step.linked_cue_ids if key in by_id]
            card = step.checkpoint
            nearby = [f for f in frames if step.start_sec <= f.timestamp_sec <= step.end_sec]
            if card and nearby:
                frame = min(nearby, key=lambda f: abs(f.timestamp_sec - card.timestamp_sec))
                card.timestamp_sec, card.frame_s3_key = frame.timestamp_sec, frame.s3_key
                card.frame_presigned_url = None
            elif card:
                step.checkpoint = None
        return StoredRecipe(
            transcript_segments=segments, prep_time_min=draft.prep_time_min,
            cook_time_min=draft.cook_time_min,
            job_id=job_id, dish_name=draft.title, subtitle=draft.subtitle,
            servings_base=draft.servings, total_time_min=draft.prep_time_min + draft.cook_time_min,
            difficulty_for_first_timer=draft.difficulty_for_first_timer,
            video_s3_key=video_s3_key, video_duration_sec=duration,
            transcript_summary=draft.summary, detected_languages=languages,
            ingredients=draft.ingredients, cues=cues, steps=steps,
            created_at_iso=datetime.now(UTC).isoformat(),
        )
