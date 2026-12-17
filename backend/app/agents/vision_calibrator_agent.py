from dataclasses import dataclass
from pathlib import Path

from pydantic import AliasChoices, BaseModel, Field, FiniteFloat

from ..models.schemas import AndaazCue, CandidateCue, ConfidenceLevel, KeyframeEvidence
from ..services import s3_service, video_service
from ..services.transcribe_service import TranscriptSegment
from .bedrock_client import Agent, get_model
from .structured import generate


@dataclass
class Burst:
    cue: CandidateCue
    frames: list[KeyframeEvidence]
    images: tuple[bytes, ...]


def prepare_burst(job_id: str, path: Path, cue: CandidateCue) -> Burst:
    frames = []
    images = []
    for index, (label, timestamp, data) in enumerate(video_service.extract_micro_burst(path, cue.timestamp_sec)):
        key = f"frames/{job_id}/{cue.cue_id}-{index}.jpg"
        s3_service.upload_bytes(data, key, "image/jpeg")
        frames.append(KeyframeEvidence(
            offset_label=label, timestamp_sec=timestamp, s3_key=key,
            presigned_url=s3_service.generate_presigned_url(key),
        ))
        images.append(data)
    return Burst(cue, frames, tuple(images))


class Calibration(BaseModel):
    spoken_phrase_english: str
    visual_evidence_note: str = Field(min_length=1, validation_alias=AliasChoices(
        "visual_evidence_note", "visual_observation"))
    calibrated_value: str = Field(min_length=1)
    numeric_amount: FiniteFloat | None = Field(default=None, ge=0)
    calibrated_unit: str | None = Field(default=None, validation_alias=AliasChoices(
        "calibrated_unit", "numeric_unit"))
    confidence: ConfidenceLevel
    reasoning: str = ""
    uncertainty_reason: str | None = None
    needs_user_confirmation: bool = False


class CalibratedCue(AndaazCue):
    reasoning: str


class VisionCalibratorAgent:
    async def calibrate(
        self, burst: Burst, segments: list[TranscriptSegment], dish_hint: str | None = None,
    ) -> AndaazCue:
        cue = burst.cue
        radius = cue.context_window_sec / 2
        window = [s for s in segments if s["start"] <= cue.timestamp_sec + radius
                  and s["end"] >= cue.timestamp_sec - radius]
        agent = Agent(
            model=get_model(), callback_handler=None,
            system_prompt=(
                "Inspect the three ordered cooking frames before, at and after the cue. "
                "Translate the quote. If there is no quote, leave translation empty. Describe "
                "the utensil, gesture, texture or change actually visible. Give a practical "
                "kitchen measure with numeric amount and unit, or an objective visual state. "
                "Use reasoning for a short evidence summary. If blocked, blurry or ambiguous, "
                "give low confidence, explain uncertainty, request confirmation, and leave "
                "unsupported amounts null. Partial evidence merits medium confidence."
            ),
        )
        result = await generate(agent, Calibration, {
            "cue": cue.model_dump(mode="json"), "dish_hint": dish_hint, "window": window,
            "frame_times": [frame.timestamp_sec for frame in burst.frames],
        }, burst.images)
        confidence = result.confidence
        if result.needs_user_confirmation and confidence == ConfidenceLevel.HIGH:
            confidence = ConfidenceLevel.MEDIUM
        reason = result.uncertainty_reason
        if confidence != ConfidenceLevel.HIGH and not reason:
            reason = result.reasoning or "Please verify this estimate against the frames."
        return CalibratedCue(
            reasoning=result.reasoning or result.visual_evidence_note,
            cue_id=cue.cue_id, timestamp_sec=cue.timestamp_sec, category=cue.category,
            spoken_phrase_original=cue.spoken_phrase, spoken_phrase_english=result.spoken_phrase_english,
            vague_term=cue.vague_term, ingredient_or_target=cue.ingredient_or_target,
            visual_observation=result.visual_evidence_note, calibrated_value=result.calibrated_value,
            numeric_amount=result.numeric_amount, numeric_unit=result.calibrated_unit,
            confidence=confidence, uncertainty_reason=reason, frames=burst.frames,
        )
