from enum import Enum
from typing import Optional, List
from pydantic import AliasChoices, BaseModel, Field, FiniteFloat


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
    VAGUE_QUANTITY = "vague_quantity"       # e.g., "thoda sa ghee", "ek chutki"
    VISUAL_DONENESS = "visual_doneness"     # e.g., "rang badal jaye", "ghee chhod de"
    TECHNIQUE_GESTURE = "technique_gesture" # e.g., "halke haath se chalao", flame level


class KeyframeEvidence(BaseModel):
    offset_label: str          # "before (-1.5s)", "exact (0.0s)", "after (+1.5s)"
    timestamp_sec: float
    s3_key: str
    presigned_url: Optional[str] = None


class AndaazCue(BaseModel):
    cue_id: str
    category: CueCategory
    timestamp_sec: float
    spoken_phrase_original: str       # e.g., "Ab ismein thoda sa desi ghee daal do"
    spoken_phrase_english: str        # e.g., "Now add a little bit of desi ghee"
    vague_term: str                   # e.g., "thoda sa"
    ingredient_or_target: str         # e.g., "Desi Ghee"
    visual_observation: str           # e.g., "Cook scoops one heaped steel tablespoon from jar"
    calibrated_value: str             # e.g., "1.5 tbsp (22 ml)" or "Deep glossy amber, moisture evaporated"
    numeric_amount: Optional[float] = None
    numeric_unit: Optional[str] = None
    confidence: ConfidenceLevel
    uncertainty_reason: Optional[str] = None
    user_confirmed: bool = False
    user_override_value: Optional[str] = None
    frames: List[KeyframeEvidence] = []

    @property
    def calibrated_unit(self) -> str | None:
        return self.numeric_unit

    @property
    def visual_evidence_note(self) -> str:
        return self.visual_observation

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
    calibrated_quantity: str          # e.g., "3/4 cup (150 g)"
    base_amount: Optional[float] = None
    unit: Optional[str] = None
    cue_id: Optional[str] = None      # Links back to AndaazCue for instant jump
    confidence: ConfidenceLevel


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


class CandidateCue(BaseModel):
    cue_id: str = ""
    timestamp_sec: FiniteFloat = Field(ge=0)
    category: CueCategory
    vague_term: str = ""
    spoken_phrase: str = Field(validation_alias=AliasChoices("spoken_phrase", "spoken_phrase_original"))
    ingredient_or_target: str = ""
    initial_estimate: str | None = None
    context_window_sec: FiniteFloat = Field(default=10, gt=0, le=10)

    @property
    def spoken_phrase_original(self) -> str:
        return self.spoken_phrase


class AskResponse(BaseModel):
    answer: str = Field(min_length=1)
    referenced_timestamp_sec: FiniteFloat = Field(ge=0)
