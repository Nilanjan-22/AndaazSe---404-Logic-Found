import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, FiniteFloat, OnErrorOmit, ValidationInfo, model_validator

from ..models.schemas import AndaazCue, CandidateCue, ConfidenceLevel, CueCategory, KeyframeEvidence
from ..services import s3_service, video_service
from ..services.transcribe_service import TranscriptSegment
from .bedrock_client import Agent, get_model
from .english import ENGLISH, display_measure, english, phonetic_ingredient_key, split_ingredient, unit_name
from .measurements import MEASURE, amount_and_unit, ingredient_key, spoken_measurement
from .structured import generate

logger = logging.getLogger(__name__)


class FrameReading(BaseModel):
    frame_index: int
    subtitle_text: str | None
    ingredient: str | None
    quantity: str | None
    clarity: int = Field(default=1, description="Legibility from 1 (partial) to 3 (fully clear)")
    visual_estimate: str | None = None
    visual_observation: str | None = None


class SubtitleCue(AndaazCue):
    """Evidence from the independent text-only scan, never a utensil estimate."""
    subtitle_locked: bool = True
    clarity: int = Field(default=1, exclude=True)


def _read_amount(quote: str, target: str) -> str | None:
    # Derive the quantity from the quoted line, not a separately guessed amount.
    line = display_measure(quote)
    if re.search(r"\d\s*(?:-|to)\s*\d", line, re.I):
        return None
    line = re.sub(r"\s*[:=-]\s*", " ", line).strip(" .")
    amount = spoken_measurement(line, target)
    if amount:
        return amount
    # A whole-item count can appear without a unit, e.g. "2 green chilies".
    count = re.fullmatch(r"(\d+)\s+(.+)", line)
    if count and ingredient_key(count[2]) == ingredient_key(target):
        return f"{count[1]} whole"
    count = re.fullmatch(r"(.+)\s+(\d+)", line)
    if count and ingredient_key(count[1]) == ingredient_key(target):
        return f"{count[2]} whole"
    return None


def save_subtitle_evidence(
    job_id: str, cues: list[AndaazCue], frames: list[tuple[float, bytes]],
    *, prefix: Literal["subtitle", "dense"] = "subtitle",
) -> None:
    """Persist only selected sweep frames, once even when neighboring cues share them."""
    images = {f"{prefix}-{i}.jpg": data for i, (_, data) in enumerate(frames)}
    uploaded: dict[str, str] = {}
    for cue in cues:
        for frame in cue.frames:
            filename = frame.s3_key
            key = f"frames/{job_id}/{filename}"
            if key not in uploaded:
                s3_service.upload_bytes(images[filename], key, "image/jpeg")
                uploaded[key] = s3_service.generate_presigned_url(key)
            frame.s3_key = key
            frame.presigned_url = uploaded[key]


@dataclass
class Burst:
    cue: CandidateCue
    frames: list[KeyframeEvidence]
    images: tuple[bytes, ...]


def prepare_burst(job_id: str, path: Path, cue: CandidateCue) -> Burst:
    frames = []
    images = []
    burst = video_service.extract_micro_burst(path, cue.timestamp_sec, wide=cue.wide_burst)
    for index, (label, timestamp, data) in enumerate(burst):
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


class StateCalibration(Calibration):
    @model_validator(mode="after")
    def state_only(self) -> "StateCalibration":
        if self.numeric_amount is not None or MEASURE.search(self.calibrated_value):
            raise ValueError("Describe only a visible cooking state, never an ingredient measurement.")
        return self


_GENERIC_INGREDIENT_WORDS = {
    phonetic_ingredient_key(word)
    for word in (
        "powder", "paste", "sauce", "leaves", "seeds", "flakes",
        "mix", "masala", "chopped", "fresh", "ground", "dried",
    )
}


def _subtitle_matches(quote: str, target: str) -> bool:
    if target.casefold() in quote.casefold():
        return True
    quote_name = MEASURE.sub("", quote).strip(" -:,.")
    if not quote_name:
        return False
    if ingredient_key(quote_name) == ingredient_key(target):
        return True
    q_key = phonetic_ingredient_key(quote_name)
    t_key = phonetic_ingredient_key(target)
    if not q_key or not t_key:
        return False
    if q_key == t_key:
        return True
    q_words = {phonetic_ingredient_key(w) for w in re.findall(r"[A-Za-z]+", quote_name)} - {""}
    t_words = {phonetic_ingredient_key(w) for w in re.findall(r"[A-Za-z]+", target)} - {""}
    if not q_words or not t_words:
        return False
    return (q_words <= t_words or t_words <= q_words) and not ((q_words & t_words) <= _GENERIC_INGREDIENT_WORDS)


class QuantityCalibration(Calibration):
    subtitle_quote: str | None = Field(default=None, description="Matching caption line translated into English.")
    subtitle_quantity: str | None = Field(
        default=None, description="Exact legible on-screen quantity for this ingredient only, translated to English."
    )
    addition_visible: bool = True
    genuinely_to_taste: bool = False

    @model_validator(mode="after")
    def validate_estimate(self, info: ValidationInfo) -> "QuantityCalibration":
        quote = display_measure(self.subtitle_quote) if self.subtitle_quote else ""
        match = MEASURE.search(quote)
        target = (info.context or {}).get("cue", {}).get("target_ingredient")
        if target and match and not MEASURE.fullmatch(quote):
            named = spoken_measurement(quote, target)
            if named:
                quote = f"{named} {target}"
                match = MEASURE.search(quote)
            elif len(MEASURE.findall(quote)) > 1 or not _subtitle_matches(quote, target):
                raise ValueError(f"Quote only a matching subtitle for {target}, or use null and estimate.")
        if match or self.subtitle_quantity:
            value = match[0] if match else display_measure(self.subtitle_quantity or "")
            amount, unit = amount_and_unit(value)
            if not amount or not unit:
                raise ValueError("Supply a readable subtitle quantity with a unit, or null.")
            self.calibrated_value = value
            self.numeric_amount, self.calibrated_unit = amount, unit
            self.confidence = ConfidenceLevel.HIGH
            self.needs_user_confirmation = False
            self.uncertainty_reason = None
            self.visual_evidence_note = f'On-screen subtitle: "{quote or value}". ' + english(self.visual_evidence_note)
            return self
        self.calibrated_value = display_measure(self.calibrated_value)
        if self.calibrated_unit:
            self.calibrated_unit = unit_name(self.calibrated_unit)
        self.needs_user_confirmation = True
        if self.confidence == ConfidenceLevel.HIGH:
            self.confidence = ConfidenceLevel.MEDIUM
        fallback = (info.context or {}).get("cue", {}).get("cue_id", "").startswith("fallback-")
        unresolved = self.calibrated_value.casefold() in {"as needed", "to taste"}
        if not self.addition_visible or self.genuinely_to_taste or (fallback and unresolved):
            self.confidence = ConfidenceLevel.LOW
            self.numeric_amount = self.calibrated_unit = None
            to_taste = self.genuinely_to_taste or self.calibrated_value.casefold() == "to taste"
            self.calibrated_value = "to taste" if to_taste else "as needed"
            return self
        amount, unit = amount_and_unit(self.calibrated_value)
        if amount is not None:
            self.numeric_amount, self.calibrated_unit = amount, unit
        if not self.numeric_amount or not self.calibrated_unit:
            raise ValueError("Visible additions need a concrete numeric amount and kitchen unit.")
        if amount is None:
            self.calibrated_value = f"{self.numeric_amount:g} {self.calibrated_unit}"
        return self


class CalibratedCue(AndaazCue):
    reasoning: str


class VisionCalibratorAgent:
    async def scan_subtitle_ingredients(
        self, frames_with_timestamps: list[tuple[float, bytes]],
        *, target_ingredients: list[str] | None = None,
    ) -> list[AndaazCue]:
        dense = target_ingredients is not None
        targets = {ingredient_key(t): t for t in target_ingredients or []}
        frames = frames_with_timestamps[:24 if dense else 12]
        prefix = "dense" if dense else "subtitle"
        pool = asyncio.Semaphore(3)
        prompt = (
            "Scan burned-in subtitles on EVERY frame independently, including the top and bottom edges. "
            "Return a JSON array with one row for EACH zero-based frame_index, even for blank frames. "
            "Always include subtitle_text, ingredient and quantity. Use null for absent fields. "
            "Repeat the index for additional ingredients in one frame. Never summarize across frames. "
            "Copy the exact matching subtitle line, including digits and fractions. Render Hindi script "
            "in Latin letters. Preserve culinary names like Chole Masala and Kashmiri Chilli. "
            "Only put explicit on-screen amounts in quantity. Ignore timers and temperatures. "
        )
        if dense:
            prompt += (
                "Only report target_ingredients or their aliases. If no readable amount is shown for "
                "a visible target, ALWAYS provide a concrete visual_estimate (1 cup, 2 tbsp, 1 whole) "
                "and English visual_observation describing the visible pile, spoon, count or pour. "
                "If an addition is entirely off camera and unlabelled, leave ingredient null. "
                "Leave visual_estimate null only for off-camera additions or explicit amounts. "
                "Never present an estimate as subtitle text."
            )
        else:
            prompt += "Read only captions. Do not infer quantities from objects."

        async def read_batch(indices: list[int]) -> list[tuple[int, FrameReading]]:
            rows = []
            # Retry missing frames or a visible ingredient with no usable reading once.
            for _ in range(2):
                inputs = {"frame_times": [frames[i][0] for i in indices]}
                if dense:
                    inputs["target_ingredients"] = list(targets.values())
                async with pool:
                    agent = Agent(model=get_model(recipe_json=True), callback_handler=None,
                                  system_prompt=prompt + ENGLISH)
                    try:
                        result = await generate(
                            agent, list[OnErrorOmit[FrameReading]], inputs,
                            tuple(frames[i][1] for i in indices), retry=False,
                        )
                    except ValueError:
                        result = []
                seen = set()
                incomplete = set()
                for row in result:
                    if 0 <= row.frame_index < len(indices):
                        index = indices[row.frame_index]
                        rows.append((index, row))
                        seen.add(index)
                        if (dense and row.ingredient and ingredient_key(row.ingredient) in targets
                                and not row.visual_estimate and not row.quantity
                                and not _read_amount(row.subtitle_text or "", row.ingredient)):
                            incomplete.add(index)
                indices = [i for i in indices if i not in seen or i in incomplete]
                if not indices:
                    break
                logger.warning("%s OCR incomplete at frame indices %s", prefix, indices)
            return rows

        batches = await asyncio.gather(*(
            read_batch(list(range(i, min(i + 4, len(frames))))) for i in range(0, len(frames), 4)
        ))
        explicit: dict[tuple[str, float, str], SubtitleCue] = {}
        estimates: dict[str, AndaazCue] = {}
        for batch in batches:
            for index, row in batch:
                if not row.ingredient:
                    continue
                try:
                    target, _ = split_ingredient(row.ingredient)
                except ValueError:
                    continue
                key = ingredient_key(target)
                if dense and key not in targets:
                    continue
                quote = (row.subtitle_text or "").strip()
                value = _read_amount(quote, target)
                if not value and row.quantity and MEASURE.fullmatch(display_measure(quote)):
                    # A number-only overlay must match the OCR amount exactly.
                    if display_measure(row.quantity) == display_measure(quote):
                        value = display_measure(quote)
                if value:
                    observation = f'On-screen subtitle: "{quote}"'
                    confidence = ConfidenceLevel.HIGH
                elif dense and row.visual_estimate:
                    value = display_measure(row.visual_estimate)
                    if not MEASURE.fullmatch(value):
                        continue
                    observation = row.visual_observation or "Estimated from the visible addition."
                    confidence = ConfidenceLevel.MEDIUM
                else:
                    continue
                amount, unit = amount_and_unit(value)
                if not amount or not unit:
                    continue
                timestamp = frames[index][0]
                evidence = []
                for i in range(max(0, index - 1), min(index + 2, len(frames))):
                    delta = frames[i][0] - timestamp
                    if dense and abs(delta) > 1.001:
                        continue
                    label = "exact (0s)" if i == index else (
                        f"before ({delta:g}s)" if i < index else f"after ({delta:+g}s)"
                    )
                    evidence.append(KeyframeEvidence(
                        timestamp_sec=frames[i][0], offset_label=label, s3_key=f"{prefix}-{i}.jpg",
                    ))
                cue = AndaazCue(
                    cue_id=f"{prefix}-{index}", category=CueCategory.QUANTITY,
                    timestamp_sec=timestamp, target_ingredient=target, vague_term="",
                    spoken_phrase_original="", spoken_phrase_english="",
                    visual_observation=observation, calibrated_value=value,
                    numeric_amount=amount, numeric_unit=unit, confidence=confidence, frames=evidence,
                )
                if confidence == ConfidenceLevel.HIGH:
                    pair = (key, amount, unit)
                    if pair not in explicit or explicit[pair].clarity < row.clarity:
                        explicit[pair] = SubtitleCue(**cue.model_dump(), clarity=row.clarity)
                else:
                    estimates.setdefault(key, cue)
        locked = {key for key, _, _ in explicit}
        cues: list[AndaazCue] = list(explicit.values())
        cues.extend(cue for key, cue in estimates.items() if key not in locked)
        cues.sort(key=lambda c: c.timestamp_sec)
        for i, cue in enumerate(cues, 1):
            cue.cue_id = f"{prefix}-{i}"
        return cues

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
                "Inspect the ordered cooking frames before, at and after the cue. "
                "FIRST read every frame for burned-in subtitles, captions and text overlays in "
                "English or Hindi. Check the full top and bottom margins on every frame. "
                "Quote ONLY the line for target_ingredient in subtitle_quote, translated into "
                "English with the exact digits, fraction and unit. Exclude neighboring spices. "
                "Use null if no matching label. A state cue describes texture or appearance only. "
                "For quantity cues, if legible text explicitly measures this "
                "ingredient, put the exact translated amount and unit in subtitle_quantity "
                "(e.g. 1/2 cup, 2 tbsp, 1 tsp, 1 whole). Use high confidence, no confirmation, "
                "and cite the subtitle. It overrides visual estimates even if the pour is hidden. "
                "Never infer subtitle_quantity from narration, timestamps or another ingredient. "
                "Only if no matching legible measurement exists, use null and follow these estimation rules. "
                "Translate the quote. If there is no quote, leave translation empty. Describe "
                "the utensil, gesture, texture or change actually visible. Give a practical "
                "kitchen measure with numeric amount and unit, or an objective visual state. "
                "Use reasoning for a short evidence summary. If blocked, blurry or ambiguous, "
                "give low confidence, explain uncertainty, request confirmation, and leave "
                "unsupported amounts null. Partial evidence merits medium confidence. "
                "On fast cuts ignore unrelated shots. For quantity estimate a concrete "
                "beginner measure (1 tsp, 2 tbsp, ½ cup) from the spoon, ladle, pour or visible "
                "pile in the pan. A visible pile counts even if the pour was cut. Return numeric_amount "
                "as a decimal and calibrated_unit. Use medium or low confidence and always set "
                "needs_user_confirmation true. Only set addition_visible false for a completely "
                "off-camera addition with no visible evidence. Reserve as needed for that case "
                "and to taste for truly adjustable salt, water or final garnish. Do not assume "
                "all salt or water is adjustable. Set genuinely_to_taste accordingly." + ENGLISH
            ),
        )
        schema = QuantityCalibration if cue.category == CueCategory.QUANTITY else StateCalibration
        result = await generate(agent, schema, {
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
            target_ingredient=cue.target_ingredient,
            spoken_phrase_original=result.spoken_phrase_english or cue.spoken_phrase,
            spoken_phrase_english=result.spoken_phrase_english or cue.spoken_phrase,
            vague_term=cue.vague_term, ingredient_or_target=cue.ingredient_or_target,
            visual_observation=result.visual_evidence_note, calibrated_value=result.calibrated_value,
            numeric_amount=result.numeric_amount, numeric_unit=result.calibrated_unit,
            confidence=confidence, uncertainty_reason=reason, frames=burst.frames,
        )