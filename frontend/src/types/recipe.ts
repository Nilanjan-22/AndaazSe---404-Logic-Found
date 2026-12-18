export type JobStage =
  | "QUEUED"
  | "UPLOADING"
  | "TRANSCRIBING"
  | "DETECTING_CUES"
  | "EXTRACTING_FRAMES"
  | "CALIBRATING_VISION"
  | "SYNTHESIZING_RECIPE"
  | "COMPLETED"
  | "FAILED";

export interface StageLog {
  stage: JobStage;
  message: string;
  timestamp_iso: string;
  duration_ms?: number | null;
}

export interface JobStatusResponse {
  job_id: string;
  title: string;
  stage: JobStage;
  progress_percent: number;
  logs: StageLog[];
  error_message?: string | null;
  recipe_ready: boolean;
}

export type ConfidenceLevel = "high" | "medium" | "low";

export type CueCategory =
  | "quantity"
  | "visual_doneness"
  | "technique_gesture";

export interface KeyframeEvidence {
  offset_label: string;
  timestamp_sec: number;
  s3_key: string;
  presigned_url?: string | null;
}

export interface AndaazCue {
  cue_id: string;
  category: CueCategory;
  target_ingredient?: string | null;
  timestamp_sec: number;
  spoken_phrase_original: string;
  spoken_phrase_english: string;
  vague_term: string;
  ingredient_or_target: string;
  visual_observation: string;
  calibrated_value: string;
  numeric_amount?: number | null;
  numeric_unit?: string | null;
  confidence: ConfidenceLevel;
  uncertainty_reason?: string | null;
  user_confirmed: boolean;
  user_verified?: boolean;
  needs_user_confirmation?: boolean;
  user_override_value?: string | null;
  frames: KeyframeEvidence[];
}

export interface CalibratedIngredient {
  name: string;
  dadi_phrase: string;
  calibrated_quantity: string;
  display_quantity?: string;
  quantity?: number | null;
  base_amount?: number | null;
  unit?: string | null;
  cue_id?: string | null;
  confidence: ConfidenceLevel;
}

export interface VisualCheckpoint {
  label: string;
  timestamp_sec: number;
  what_to_look_for: string;
  what_to_smell_or_hear: string;
  rookie_mistake_warning: string;
  frame_s3_key: string;
  frame_presigned_url?: string | null;
}

export interface RecipeStep {
  step_number: number;
  title: string;
  start_sec: number;
  end_sec: number;
  instruction: string;
  heat_level: string;
  estimated_duration_min: number;
  dadi_tip?: string | null;
  checkpoint?: VisualCheckpoint | null;
  linked_cue_ids: string[];
}

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
  original_text?: string | null;
  translated_text?: string | null;
}

export interface RecipeArtifact {
  job_id: string;
  dish_name: string;
  subtitle: string;
  servings_base: number;
  total_time_min: number;
  difficulty_for_first_timer: string;
  video_s3_key: string;
  video_presigned_url?: string | null;
  video_duration_sec: number;
  transcript_summary: string;
  transcript?: TranscriptSegment[];
  detected_languages: string[];
  ingredients: CalibratedIngredient[];
  cues: AndaazCue[];
  steps: RecipeStep[];
  created_at_iso: string;
}

// Section 5 names the gallery model without specifying its fields.
export type RecipeSummary = Pick<
  RecipeArtifact,
  "job_id" | "dish_name" | "subtitle" | "total_time_min" | "created_at_iso"
> & { cook_name?: string | null; cue_count?: number | null };

export interface AskResponse {
  answer: string;
  referenced_timestamp_sec: number;
}
