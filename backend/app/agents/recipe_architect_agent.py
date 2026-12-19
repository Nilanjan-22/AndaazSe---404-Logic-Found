import re
from datetime import UTC, datetime

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from ..models.schemas import (
    AndaazCue, CalibratedIngredient, ConfidenceLevel, CueCategory, RecipeArtifact, RecipeStep, VisualCheckpoint,
)
from ..services.recipe_store import StoredRecipe
from ..services.transcribe_service import TranscriptSegment
from .bedrock_client import Agent, get_model
from .english import ENGLISH, display_measure, english, phonetic_ingredient_key, split_ingredient, unit_name
from .measurements import amount_and_unit, spoken_measurement
from .structured import generate
from .vision_calibrator_agent import SubtitleCue


class CheckpointDraft(VisualCheckpoint):
    frame_s3_key: str = ""


class StepDraft(RecipeStep):
    model_config = ConfigDict(allow_inf_nan=False)
    checkpoint: CheckpointDraft | None = None


class IngredientDraft(CalibratedIngredient):
    model_config = ConfigDict(allow_inf_nan=False)
    calibrated_quantity: str = Field(
        default="as needed", validation_alias=AliasChoices("calibrated_quantity", "display_quantity"),
    )
    spoken_quantity: str | None = Field(
        default=None, description="English rendering of the spoken measurement, or null for visual estimates."
    )

    @field_validator("calibrated_quantity", mode="before")
    @classmethod
    def missing_display(cls, value: object) -> object:
        return "as needed" if value is None else value

    @model_validator(mode="after")
    def clean_ingredient(self) -> "IngredientDraft":
        self.name, embedded = split_ingredient(self.name)
        self.dadi_phrase = english(self.dadi_phrase)
        self.calibrated_quantity = display_measure(self.calibrated_quantity)
        if re.fullmatch(r"\d+(?:\.\d+|/\d+)?", self.calibrated_quantity):
            self.calibrated_quantity += " " + unit_name(self.unit or "whole")
        amount, unit = amount_and_unit(self.calibrated_quantity)
        if amount is None and embedded:
            self.calibrated_quantity = embedded
            amount, unit = amount_and_unit(embedded)
        if amount is not None:
            self.base_amount, self.unit = amount, unit
        elif self.unit:
            self.unit = unit_name(self.unit)
        if self.base_amount is not None and not self.unit:
            self.unit = "whole"
        return self


class RecipeDraft(BaseModel):
    title: str = Field(min_length=1)
    subtitle: str
    summary: str
    servings: int = Field(gt=0)
    prep_time_min: int = Field(ge=0)
    cook_time_min: int = Field(ge=0)
    difficulty_for_first_timer: str
    ingredients: list[IngredientDraft] = Field(min_length=1)
    steps: list[StepDraft] = Field(min_length=1)

    @model_validator(mode="after")
    def check_step_times(self, info: ValidationInfo) -> "RecipeDraft":
        duration = (info.context or {}).get("duration_sec", float("inf"))
        self.steps.sort(key=lambda step: step.start_sec)
        for index, step in enumerate(self.steps):
            step.step_number = index + 1
            step.start_sec = max(0.0, step.start_sec)
            next_start = self.steps[index + 1].start_sec if index + 1 < len(self.steps) else duration
            step.end_sec = min(step.end_sec, duration, next_start)
            if step.end_sec <= step.start_sec:
                raise ValueError(
                    f"Step {index + 1} has invalid times {step.start_sec}-{step.end_sec}s. "
                    f"Use distinct, increasing step starts within {duration}s."
                )
        return self


class Translations(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_min_length=1)
    translated_text: dict[str, str]

    @model_validator(mode="after")
    def check_indices(self, info: ValidationInfo) -> "Translations":
        segments = (info.context or {}).get("segments")
        if segments is not None and self.translated_text.keys() != segments.keys():
            raise ValueError("Return exactly one English translation per supplied segment index.")
        return self


def _resolve_ingredients(
    ingredients: list[IngredientDraft], cues: list[AndaazCue], transcript: str,
) -> None:
    quantities = {c.cue_id: c for c in cues if c.category == CueCategory.QUANTITY}
    # Rank by provenance before confidence, independently of the video timestamps.
    def priority(cue: AndaazCue) -> tuple[int, bool, bool]:
        return (max(1, cue.clarity) if isinstance(cue, SubtitleCue) else 0,
                bool(cue.numeric_amount), cue.confidence == ConfidenceLevel.HIGH)

    by_name: dict[str, AndaazCue] = {}
    for cue in quantities.values():
        key = phonetic_ingredient_key(cue.ingredient_or_target)
        existing = by_name.get(key)
        if not existing or priority(cue) > priority(existing):
            by_name[key] = cue
    # Keep display names separate from the canonical IDs used for joins.
    def row_priority(item: IngredientDraft) -> tuple[bool, bool, bool, bool]:
        return (bool(item.base_amount), bool(item.cue_id), bool(item.spoken_quantity),
                item.confidence == ConfidenceLevel.HIGH)

    unique: dict[str, IngredientDraft] = {}
    for item in ingredients:
        key = phonetic_ingredient_key(item.name)
        previous = unique.get(key)
        if previous is None or row_priority(item) > row_priority(previous):
            unique[key] = item
    ingredients[:] = unique.values()
    linked = {item.cue_id for item in ingredients}
    for key, cue in by_name.items():
        if key and key not in unique and (isinstance(cue, SubtitleCue) or cue.cue_id not in linked):
            ingredients.append(IngredientDraft(
                name=cue.ingredient_or_target, dadi_phrase=cue.spoken_phrase_original,
                calibrated_quantity=cue.calibrated_value, confidence=cue.confidence, cue_id=cue.cue_id,
            ))
    for item in ingredients:
        source = by_name.get(phonetic_ingredient_key(item.name))
        linked_cue = quantities.get(item.cue_id or "")
        if not source and not isinstance(linked_cue, SubtitleCue):
            source = linked_cue
        spoken = spoken_measurement(transcript, item.name)
        if (not spoken and item.spoken_quantity and item.spoken_quantity in item.dadi_phrase
                and amount_and_unit(display_measure(item.spoken_quantity))[0] is not None):
            spoken = item.spoken_quantity
        if spoken and not isinstance(source, SubtitleCue):
            spoken = display_measure(spoken)
            item.cue_id = None
            item.calibrated_quantity = spoken
            amount, unit = amount_and_unit(spoken)
            if amount is not None:
                item.base_amount, item.unit = amount, unit
            item.confidence = ConfidenceLevel.HIGH
            continue
        if not source or not source.numeric_amount:
            if item.base_amount and item.unit:
                if not amount_and_unit(item.calibrated_quantity)[0]:
                    item.calibrated_quantity = f"{item.base_amount:g} {item.unit}"
                continue
            item.cue_id = source.cue_id if source else None
            item.base_amount = item.unit = None
            label = source.calibrated_value if source else item.calibrated_quantity
            item.calibrated_quantity = "to taste" if label.casefold() == "to taste" else "as needed"
            item.confidence = ConfidenceLevel.LOW
            continue
        item.cue_id = source.cue_id
        if isinstance(source, SubtitleCue):
            item.name = source.ingredient_or_target
        item.calibrated_quantity = source.calibrated_value
        item.base_amount, item.unit = source.numeric_amount, source.numeric_unit
        item.confidence = source.confidence


class RecipeArchitectAgent:
    async def translate_transcript(self, segments: list[TranscriptSegment]) -> list[TranscriptSegment]:
        """Translate in order once per video. Only source data supplies text and timestamps."""
        transcript: list[TranscriptSegment] = []
        for start in range(0, len(segments), 40):
            batch = segments[start:start + 40]
            agent = Agent(
                model=get_model(recipe_json=True), callback_handler=None,
                system_prompt=(
                    "Translate transcript segments. Return only translated_text, a JSON object mapping "
                    "each supplied index to its English translation. Preserve every index and measurement. "
                    "Never echo the source text, timestamps or metadata. Keep English speech intact." + ENGLISH
                ),
            )
            originals = {
                str(i): row["original_text"] if row.get("original_text") is not None else row["text"]
                for i, row in enumerate(batch, start)
            }
            translations = await generate(agent, Translations, {"segments": originals})
            for i, row in enumerate(batch, start):
                translated = translations.translated_text[str(i)]
                transcript.append(TranscriptSegment(
                    start=row["start"], end=row["end"], original_text=originals[str(i)],
                    text=translated, translated_text=translated,
                ))
        return transcript

    async def synthesize(
        self, job_id: str, video_s3_key: str, duration: float, segments: list[TranscriptSegment],
        languages: list[str], cues: list[AndaazCue], dish_hint: str | None, cook_name: str | None,
    ) -> RecipeArtifact:
        agent = Agent(
            model=get_model(recipe_json=True), callback_handler=None,
            system_prompt=(
                "Create a beginner-friendly family recipe from the transcript and observations. "
                "Return only the recipe draft fields. Do not repeat the transcript, cues or frames. "
                "Keep the original Romanized dish title and culinary ingredient names. Prefer the "
                "subtitle spelling. Read every transcript_segment and include EVERY distinct food "
                "ingredient mentioned in speech, subtitles, or steps once—never restrict ingredients "
                "to items present in cues. If an ingredient is spoken in the transcript without a "
                "spoken amount or quantity cue, still include it in ingredients with base_amount "
                "null, unit null, cue_id null, spoken_quantity null, and calibrated_quantity "
                "'to taste' (if stated to taste) or 'as needed'—spoken mention is valid evidence. "
                "Translate dadi_phrase into natural English. Link cue_id for quantities only. "
                "Use food names alone, never quantity or unit prefixes. Put numeric quantity "
                "in base_amount as a float with unit such as cup, tbsp, tsp, whole, g or ml. "
                "Highest priority is a subtitle_locked cue. Copy it exactly into ingredients and "
                "instructions, even when the narration conflicts. Otherwise preserve spoken amounts "
                "exactly in English in spoken_quantity and calibrated_quantity, including fractions. "
                "Never replace a spoken amount with a visual guess. For every ingredient that has a "
                "quantity cue, set spoken_quantity null and use its exact target name, cue_id, "
                "calibrated_value, numeric amount and unit. Never substitute as needed when a cue "
                "estimate or spoken amount exists. Never use doneness or gesture cues as quantities. "
                "Keep low confidence estimates explicit. Distinguish real cooking minutes from "
                "video seconds. Supply ordered non-overlapping steps within the video, heat, "
                "warm dadi tips, and visual checkpoints for critical changes. Include what to "
                "see, smell or hear and a rookie mistake warning. Use actual frame times for "
                "checkpoints. Leave media keys blank and URLs null. Never invent quantities or "
                "ingredients not present in the transcript or cues." + ENGLISH
            ),
        )
        draft = await generate(agent, RecipeDraft, {
            "dish_hint": dish_hint, "cook_name": cook_name, "duration_sec": duration,
            "transcript_segments": [
                {"start": s["start"], "end": s["end"], "text": s["text"]} for s in segments
            ],
            "cues": [c.model_dump(mode="json", exclude={
                "frames": {"__all__": {"presigned_url", "s3_key"}}
            }) for c in cues],
        })
        by_id = {c.cue_id: c for c in cues}
        _resolve_ingredients(draft.ingredients, cues, " ".join(s["text"] for s in segments))
        steps = draft.steps
        frames = [frame for cue in cues for frame in cue.frames]
        for step in steps:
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
            prep_time_min=draft.prep_time_min,
            cook_time_min=draft.cook_time_min,
            job_id=job_id, dish_name=draft.title, subtitle=draft.subtitle,
            servings_base=draft.servings, total_time_min=draft.prep_time_min + draft.cook_time_min,
            difficulty_for_first_timer=draft.difficulty_for_first_timer,
            video_s3_key=video_s3_key, video_duration_sec=duration,
            transcript_summary=draft.summary, detected_languages=languages,
            ingredients=draft.ingredients, cues=cues, steps=steps,
            created_at_iso=datetime.now(UTC).isoformat(),
        )
