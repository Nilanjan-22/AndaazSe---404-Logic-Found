from enum import Enum
from typing import Optional, List
from pydantic import AliasChoices, BaseModel, Field, FiniteFloat, computed_field, model_validator
from typing_extensions import NotRequired, TypedDict


class TranscriptSegment(TypedDict):
    start: float
    end: float
    text: str
    original_text: NotRequired[str | None]
    translated_text: NotRequired[str | None]


class JobStage(str, Enum):
    QUEUED = "QUEUED"
    UPLOADING = "UPLOADING"
    TRANSCRIBING = "TRANSCRIBING"
    DETECTING_CUES = "DETECTING_CUES"
    EXTRACTING_FRAMES = "EXTRACTING_FRAMES"
    CALIBRATING_VISION = "CALIBRATING_VISION"
    SYNTHESIZING_RECIPE = "SYNTHESIZING_RECIPE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class StageLog(BaseModel):
    stage: JobStage
    message: str
    timestamp_iso: str
    duration_ms: Optional[int] = None


class JobStatusResponse(BaseModel):
    job_id: str
    title: str
    stage: JobStage
    progress_percent: int = Field(ge=0, le=100)
    logs: List[StageLog] = []
    error_message: Optional[str] = None
    recipe_ready: bool = False


class ConfidenceLevel(str, Enum):
    HIGH = "high"       # Clear gesture/pan view matching audio
    MEDIUM = "medium"   # Partially visible, inferred from container/context
    LOW = "low"         # Camera blocked/blurry -> triggers UI human confirmation


class CueCategory(str, Enum):
    QUANTITY = "quantity"
    VISUAL_DONENESS = "visual_doneness"     # e.g., "rang badal jaye", "ghee chhod de"
    TECHNIQUE_GESTURE = "technique_gesture" # e.g., "halke haath se chalao", flame level

    @classmethod
    def _missing_(cls, value: object):
        return cls.QUANTITY if value == "vague_quantity" else None


class KeyframeEvidence(BaseModel):
    offset_label: str          # "before (-1.5s)", "exact (0.0s)", "after (+1.5s)"
    timestamp_sec: float
    s3_key: str
    presigned_url: Optional[str] = None


class TargetedCue(BaseModel):
    category: CueCategory
    target_ingredient: str | None = None
    ingredient_or_target: str = ""

    @model_validator(mode="after")
    def resolve_target(self) -> "TargetedCue":
        if self.target_ingredient or self.category == CueCategory.QUANTITY:
            self.category = CueCategory.QUANTITY
            target = (self.target_ingredient or self.ingredient_or_target).strip()
            if not target:
                raise ValueError("Quantity cues require a target ingredient")
            self.target_ingredient = self.ingredient_or_target = target
        return self


class AndaazCue(TargetedCue):
    cue_id: str
    timestamp_sec: float
    spoken_phrase_original: str       # e.g., "Ab ismein thoda sa desi ghee daal do"
    spoken_phrase_english: str        # e.g., "Now add a little bit of desi ghee"
    vague_term: str                   # e.g., "thoda sa"
    visual_observation: str           # e.g., "Cook scoops one heaped steel tablespoon from jar"
    calibrated_value: str             # e.g., "1.5 tbsp (22 ml)" or "Deep glossy amber, moisture evaporated"
    numeric_amount: Optional[float] = None
    numeric_unit: Optional[str] = None
    confidence: ConfidenceLevel
    uncertainty_reason: Optional[str] = None
    user_confirmed: bool = Field(default=False, validation_alias=AliasChoices("user_confirmed", "user_verified"))
    user_override_value: Optional[str] = None
    frames: List[KeyframeEvidence] = []

    @model_validator(mode="after")
    def migrate_measured_cue(self) -> "AndaazCue":
        # Older artifacts sometimes classified a numeric ingredient measure as a state.
        if self.numeric_amount is not None and self.numeric_unit and self.ingredient_or_target:
            self.category = CueCategory.QUANTITY
            self.target_ingredient = self.ingredient_or_target
        return self

    @computed_field
    @property
    def user_verified(self) -> bool:
        return self.user_confirmed

    @property
    def calibrated_unit(self) -> str | None:
        return self.numeric_unit

    @property
    def visual_evidence_note(self) -> str:
        return self.visual_observation

    @computed_field
    @property
    def needs_user_confirmation(self) -> bool:
        return not self.user_confirmed and self.confidence != ConfidenceLevel.HIGH

    @property
    def keyframe_evidence(self) -> list[KeyframeEvidence]:
        return self.frames

    @property
    def user_overridden(self) -> bool:
        return self.user_confirmed and self.user_override_value is not None


class CalibratedIngredient(BaseModel):
    name: str
    dadi_phrase: str                  # e.g., "andaaze se cheeni"
    calibrated_quantity: str = Field(validation_alias=AliasChoices("calibrated_quantity", "display_quantity"))
    base_amount: Optional[float] = Field(default=None, validation_alias=AliasChoices("base_amount", "quantity"))
    unit: Optional[str] = None
    cue_id: Optional[str] = None      # Links back to AndaazCue for instant jump
    confidence: ConfidenceLevel

    @computed_field
    @property
    def display_quantity(self) -> str:
        return self.calibrated_quantity

    @computed_field
    @property
    def quantity(self) -> float | None:
        """Numeric quantity, serialized as base_amount for the existing recipe scaler."""
        return self.base_amount


class VisualCheckpoint(BaseModel):
    label: str                        # e.g., "Ready for Milk"
    timestamp_sec: float
    what_to_look_for: str             # e.g., "Shredded carrots shrink by ~35% and turn glossy orange"
    what_to_smell_or_hear: str        # e.g., "Sweet caramelized aroma; loud sizzling softens to gentle hiss"
    rookie_mistake_warning: str       # e.g., "Adding milk while carrots look matte/raw causes watery halwa"
    frame_s3_key: str
    frame_presigned_url: Optional[str] = None


class RecipeStep(BaseModel):
    step_number: int
    title: str
    start_sec: float
    end_sec: float
    instruction: str
    heat_level: str                   # "Low", "Medium-Low", "Medium", "High"
    estimated_duration_min: int
    dadi_tip: Optional[str] = None
    checkpoint: Optional[VisualCheckpoint] = None
    linked_cue_ids: List[str] = []


class RecipeArtifact(BaseModel):
    job_id: str
    dish_name: str
    subtitle: str                     # e.g., "Dadi's Winter Gajar Ka Halwa"
    servings_base: int = 4
    total_time_min: int
    difficulty_for_first_timer: str   # "Beginner-Friendly", "Moderate"
    video_s3_key: str
    video_presigned_url: Optional[str] = None
    video_duration_sec: float
    transcript_summary: str
    transcript: list[TranscriptSegment] = Field(default_factory=list)
    detected_languages: List[str]     # e.g., ["hi-IN", "en-IN"]
    ingredients: List[CalibratedIngredient]
    cues: List[AndaazCue]
    steps: List[RecipeStep]
    created_at_iso: str

    @property
    def title(self) -> str:
        return self.dish_name

    @property
    def summary(self) -> str:
        return self.transcript_summary

    @property
    def servings(self) -> int:
        return self.servings_base


class RecipeSummary(BaseModel):
    job_id: str
    dish_name: str
    subtitle: str
    total_time_min: int
    created_at_iso: str


class CandidateCue(TargetedCue):
    cue_id: str = ""
    timestamp_sec: FiniteFloat = Field(ge=0)
    vague_term: str = ""
    spoken_phrase: str = Field(validation_alias=AliasChoices("spoken_phrase", "spoken_phrase_original"))
    wide_burst: bool = Field(default=False, exclude=True)
    initial_estimate: str | None = None
    context_window_sec: FiniteFloat = Field(default=10, gt=0, le=10)

    @property
    def spoken_phrase_original(self) -> str:
        return self.spoken_phrase


class AskResponse(BaseModel):
    answer: str = Field(min_length=1)
    referenced_timestamp_sec: FiniteFloat = Field(ge=0)
