# SSOT: Andaaz Se — Multimodal Heritage Recipe Decoder

> **Document Purpose:** Canonical Single Source of Truth (`docs/SSOT.md`) for **WeMakeDevs × AWS Winter Hacks (Dec 17–20, 2026)**. Every API route, Pydantic schema, AWS service configuration, Strands Agent contract, and UI state in this repository must strictly conform to this document. Do not invent fields, endpoints, or AWS SDK signatures outside this specification.

## 1. Product Vision & The Core Technical Problem

**Problem:** Indian family recipes live in instinct, not measurements. When a grandmother (*dadi*) cooks *gajar ka halwa* on camera, her running Hinglish commentary uses unmeasurable phrases (*"thoda sa ghee"*, *"andaze se cheeni"*, *"jab tak rang badal jaye"*, *"bas itna"*) paired with physical hand gestures and visual pan transformations that audio alone cannot capture.

**The Hard Part We Solve:**

1. **Audio-Visual Misalignment:** Mapping spoken vague cues at timestamp $t$ to the exact physical gesture (pinch, ladle, heaped spoon, palm-full) happening in the surrounding video window $[t - 1.5\text{s}, t + 1.5\text{s}]$.
2. **Hinglish Code-Switching:** Accurately capturing mixed Hindi + English kitchen vocabulary with word-level timestamps using **Amazon Transcribe**.
3. **Visual Doneness Checkpoints:** Translating subjective sensory cues (*"ghee chhod de"*, *"carrots darken"*) into high-resolution side-by-side keyframe checkpoints so a first-timer knows *exactly* what the pan should look like before moving to the next step.
4. **Honest Uncertainty Handling:** Detecting when the camera is blocked or a gesture is ambiguous and flagging it as `low` confidence for 1-tap human confirmation rather than hallucinating quantities.

**Target Persona:** A college student or first-time cook in winter recreating a family dish from a phone video recorded in a noisy home kitchen.

## 2. System Architecture & End-to-End Pipeline

```text
[Next.js Frontend (AWS Amplify / Local)]
        │
        │ 1. Upload MP4/MOV or Select Sample Video
        ▼
[FastAPI Backend (Python 3.11+ on EC2 t3.medium / App Runner / Local)]
        │
        ├──► 2. Upload Raw Video ──────────────────────────► [Amazon S3]
        │                                                    (uploads/, frames/,
        ├──► 3. StartTranscriptionJob                        transcripts/, recipes/)
        │       (IdentifyMultipleLanguages: hi-IN, en-IN) ─► [Amazon Transcribe]
        │                                                           │
        │◄── 4. Word-Level Timestamped Transcript JSON ─────────────┘
        │
        ├──► 5. Multi-Agent Pipeline [AWS Strands Agents SDK + Amazon Bedrock]
        │       │
        │       ├─► Agent 1: CueExtractorAgent (Amazon Nova Pro)
        │       │     Scans transcript -> finds vague quantity cues & visual cues
        │       │     Returns timestamp windows [t-1.5s, t, t+1.5s]
        │       │
        │       ├─► Deterministic Tool: extract_keyframe_bursts (FFmpeg + Pillow)
        │       │     Extracts high-res 3-frame micro-bursts per cue (960px, q=85)
        │       │     Uploads JPEGs to S3
        │       │
        │       ├─► Agent 2: VisionCalibratorAgent (Multimodal Amazon Nova Pro)
        │       │     Inspects 3-frame JPEG bursts + Hinglish snippet
        │       │     Translates gestures -> calibrated measurements + confidence
        │       │     Translates pan states -> visual doneness checkpoints
        │       │
        │       └─► Agent 3: RecipeArchitectAgent (Amazon Nova Pro)
        │             Synthesizes beginner-proof recipe, scaled ingredients,
        │             mistake warnings, and Cook-Along Q&A index
        │
        ├──► 6. Persist Final Recipe JSON ─────────────────► [Amazon S3]
        └──► 7. Persist Job State & Metadata ──────────────► [Amazon DynamoDB]
```

## 3. Locked Tech Stack & AWS Service Contracts (High-Performance Config)

| Layer | Technology | Exact Role & Configuration |
| :--- | :--- | :--- |
| **Frontend** | Next.js 15 (App Router), TypeScript, Tailwind CSS, `lucide-react` | Upload UI, Live Pipeline Stepper, Synced Video + **Andaaz Decoder**, Visual Checkpoint Cards, Cook-Along Mode |
| **Backend** | Python 3.11+, FastAPI, `uvicorn`, `pydantic>=2.0`, `boto3` | Async background pipeline orchestrator, REST API, presigned S3 URL generator |
| **Video Processing** | `ffmpeg` (CLI via `subprocess`) + `Pillow` | Exact timestamp 3-frame micro-burst JPEG extraction (**`960px` width, JPEG quality `85`** for crisp utensil & pan texture detail) |
| **Agent Framework** | `strands-agents` (AWS Open Source SDK) | Multi-agent orchestration (`Agent`, `@tool`, `BedrockModel`, Pydantic structured outputs) |
| **Foundation Model (Primary)** | **Amazon Bedrock** — `us.amazon.nova-pro-v1:0` | Highest-accuracy first-party AWS multimodal model for vision calibration, Hinglish reasoning, and recipe synthesis (100% covered by AWS credits) |
| **Foundation Model (Fast/Fallback)** | **Amazon Bedrock** — `us.amazon.nova-2-lite-v1:0` | Low-latency fallback and optional fast model for interactive Cook-Along Q&A |
| **Speech-to-Text** | **Amazon Transcribe** | Batch `start_transcription_job` with `IdentifyMultipleLanguages=True` and `LanguageOptions=['hi-IN', 'en-IN']` for Hinglish word-level timestamps |
| **Object Storage** | **Amazon S3** | Single bucket `andaaz-se-media-<unique-id>` with prefixes `uploads/`, `transcripts/`, `frames/`, `recipes/` |
| **State & Metadata** | **Amazon DynamoDB** | Single table `AndaazSeJobs` (`PK: job_id`, On-Demand) tracking live pipeline stages, timestamps, and recipe pointers |
| **Deployment** | **AWS Amplify** (Frontend) + **EC2 `t3.medium` or App Runner (2 vCPU / 4 GB RAM)** (Backend with FFmpeg) | Fast, zero-bottleneck cloud execution with public shareable URL for judges |

### Critical AWS SDK & Credit Rules (Zero-Hallucination Constraints for Codegen)

* **First-Party Credit Guarantee:** Use **only** first-party Amazon Nova models (`us.amazon.nova-pro-v1:0`, `us.amazon.nova-2-lite-v1:0`) on Bedrock. Do **not** invoke third-party Marketplace models (e.g., Anthropic Claude) so 100% of usage draws from the $200 AWS credit pool with $0 real card charges.
* **Amazon Transcribe Rule:** When using `IdentifyMultipleLanguages=True`, do **NOT** pass `LanguageCode` or `IdentifyLanguage` in the same request—Transcribe rejects requests containing more than one of those three parameters. Pass `IdentifyMultipleLanguages=True` and `LanguageOptions=['hi-IN', 'en-IN']`, and ensure test videos contain at least 30 seconds of speech for reliable multi-language detection.
* **Strands Multimodal Input Format:** Pass images into a Strands `Agent` using Bedrock Converse content blocks:
  ```python
  content_blocks = [
      {"image": {"format": "jpeg", "source": {"bytes": jpeg_bytes}}},
      {"text": prompt_text},
  ]
  ```
  Resize keyframes to max width **`960px`** and JPEG quality **`85`** before passing bytes so Nova Pro can clearly read spoon heaps, hand pinches, and pan color/oil separation.
* **AWS Region Lock:** Standardize all services (S3, Transcribe, DynamoDB, Bedrock) in **`us-east-1`** to guarantee full availability of `us.amazon.nova-pro-v1:0` and `us.amazon.nova-2-lite-v1:0` with zero cross-region S3 transfer latency.
* **Cue & Frame Budget:** Support demo videos up to **5 minutes** and cap extracted frames at **max 36 frames per video** (up to 12 high-value cues × 3 frames). Even with Nova Pro and high-res frames, a full run stays well under ~$0.25 in credits.

## 4. Canonical Data Schemas (`backend/app/models/schemas.py`)

Both FastAPI and Next.js TypeScript interfaces (`frontend/src/types/recipe.ts`) must mirror these exact models.

### 4.1 Job Status & Pipeline Telemetry

```python
from enum import Enum
from typing import Optional, List
from pydantic import BaseModel, Field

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
```

### 4.2 Multimodal Cue Resolution & Visual Checkpoints (The Core IP)

```python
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
```

### 4.3 Complete Recipe Artifact

```python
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
```

## 5. REST API Contract (`backend/app/api/routes.py`)

| Method | Endpoint | Request | Response | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | — | `{"status": "ok", "aws_region": "...", "bedrock_model": "..."}` | Verify backend & AWS creds |
| `POST` | `/api/jobs/upload` | `multipart/form-data` (`file`, `dish_hint`, `cook_name`) | `{"job_id": "...", "stage": "QUEUED"}` | Upload video to S3 and start background Strands pipeline |
| `POST` | `/api/jobs/demo` | `{"sample_id": "gajar-halwa"}` | `{"job_id": "...", "stage": "COMPLETED"}` | Instant pre-verified demo recipe (or live re-run option with `{"live_rerun": true}`) |
| `GET` | `/api/jobs/{job_id}/status` | Path `job_id` | `JobStatusResponse` | Polled every 2s by frontend Live Pipeline Stepper |
| `GET` | `/api/recipes` | — | `List[RecipeSummary]` | Gallery of previously decoded family recipes |
| `GET` | `/api/recipes/{job_id}` | Path `job_id` | `RecipeArtifact` (with fresh 1-hr S3 presigned URLs) | Full interactive recipe page |
| `PATCH` | `/api/recipes/{job_id}/cues/{cue_id}` | `{"override_value": "2 tbsp", "confirmed": true}` | Updated `AndaazCue` | Human-in-the-loop override for `low`/`medium` confidence cues |
| `POST` | `/api/recipes/{job_id}/ask` | `{"question": "...", "current_step": 3}` | `{"answer": "...", "referenced_timestamp_sec": 74.2}` | Strands Cook-Along Copilot grounded in transcript + visual checkpoints |

## 6. Strands Agents Design Specification (`backend/app/agents/`)

All agents use **`strands-agents`** with `BedrockModel(model_id=settings.BEDROCK_MODEL_ID, region_name=settings.AWS_REGION)` defaulting to **`us.amazon.nova-pro-v1:0`**.

1. **`CueExtractorAgent` (`cue_extractor.py`)**
   * **Input:** Timestamped transcript segments (`[{start, end, text}]`) parsed from Amazon Transcribe's `items` array.
   * **System Prompt Goal:** Identify every moment where spoken language is **underspecified without vision**:
     * Vague Hindi/Hinglish/English quantifiers: *thoda sa, chutki bhar, mutthi bhar, andaaze se, itna, bas, ek chamach (heap vs level), aadha, little bit, pinch, handful, splash*.
     * Visual/state transitions: *rang badal jaye, bhun jaye, ghee chhod de, gaadha ho jaye, ubal aa jaye, soft ho jaye, golden, caramelized*.
     * Implicit gestures: *ise aise milao, itni aanch rakho, dekho aisa dikhna chahiye*.
   * **Output:** Strict JSON list of up to **12 prioritized `CandidateCue`** objects (`timestamp_sec`, `category`, `vague_term`, `spoken_phrase_original`, `ingredient_or_target`).
   * **Fallback Tool:** If fewer than 3 cues are detected (e.g., quiet video), automatically inject evenly spaced scene-change timestamps via FFmpeg `select='gt(scene,0.3)'`.

2. **`VisionCalibratorAgent` (`vision_calibrator.py`)**
   * **Input per Cue:** 3 high-res JPEG byte buffers (`t - 1.5s`, `t`, `t + 1.5s`) + 10-second transcript window around `t` + dish context.
   * **Task:** Inspect the 3-frame temporal sequence (seeing the spoon *enter*, *pour*, and *leave* is vastly more accurate than 1 static frame). Output:
     * `visual_observation`: Concrete physical description of utensil/hand/pan.
     * `calibrated_value`: Standard kitchen measure (`tsp`, `tbsp`, `cup`, `ml`, `g`, `katori`) or objective visual state.
     * `confidence`: `high`, `medium`, or `low` + `uncertainty_reason` if occluded/blurry.
   * **Parallelism:** Execute cue calibrations concurrently via `asyncio.gather` (max concurrency = 4 for fast turnaround).

3. **`RecipeArchitectAgent` (`recipe_architect.py`)**
   * **Input:** Full transcript + all calibrated `AndaazCue` results + dish metadata.
   * **Task:** Synthesize the complete `RecipeArtifact`:
     * Deduplicate ingredients and attach exact `dadi_phrase` + `calibrated_quantity` + `cue_id`.
     * Break cooking flow into chronological `RecipeStep` blocks with `start_sec`/`end_sec`.
     * Attach `VisualCheckpoint` cards to critical inflection steps (e.g., *"Before Adding Milk"*, *"When Ghee Separates"*).
     * Generate beginner-friendly `rookie_mistake_warning` and warm `dadi_tip` notes.

4. **`CookAlongAgent` (`cook_along_agent.py`)**
   * **Tools (`@tool`):** `get_step_details(step_number)`, `search_transcript_and_cues(query)`.
   * **Task:** Answer real-time kitchen panic questions (e.g., *"My milk is curdling"*, *"How much sugar for 6 people?"*) grounded strictly in the recipe artifact, citing exact video timestamps.

## 7. Repository Structure

```text
andaaz-se/
├── docs/
│   └── SSOT.md                        # This exact file (keep updated)
├── backend/
│   ├── requirements.txt               # fastapi, uvicorn, boto3, strands-agents, pydantic, python-multipart, pillow, python-dotenv
│   ├── .env.example                   # AWS_REGION, S3_BUCKET_NAME, DDB_TABLE_NAME, BEDROCK_MODEL_ID, BEDROCK_FAST_MODEL_ID
│   ├── app/
│   │   ├── main.py                    # FastAPI app + CORS + router mount
│   │   ├── config.py                  # Pydantic BaseSettings
│   │   ├── models/
│   │   │   └── schemas.py             # Exact canonical Pydantic models (Section 4)
│   │   ├── services/
│   │   │   ├── s3_service.py          # Upload, download JSON, generate presigned URLs
│   │   │   ├── transcribe_service.py  # Start job, poll, parse word-level Hinglish timestamps
│   │   │   ├── dynamo_service.py      # Job status & recipe metadata CRUD
│   │   │   └── video_service.py       # FFmpeg duration + 3-frame micro-burst JPEG extraction
│   │   ├── agents/
│   │   │   ├── bedrock_client.py      # Shared Strands BedrockModel factory (Nova Pro + Nova 2 Lite)
│   │   │   ├── cue_extractor.py       # Agent 1
│   │   │   ├── vision_calibrator.py   # Agent 2 (multimodal)
│   │   │   ├── recipe_architect.py    # Agent 3
│   │   │   └── cook_along_agent.py    # Interactive Cook-Along Copilot
│   │   ├── pipeline/
│   │   │   └── orchestrator.py        # End-to-end async pipeline + stage logging
│   │   └── api/
│   │       └── routes.py              # All REST endpoints (Section 5)
│   └── sample_data/
│       └── seed_demo.py               # Uploads/seeds golden Gajar Ka Halwa demo into S3+DDB
├── frontend/
│   ├── package.json
│   ├── .env.local.example             # NEXT_PUBLIC_API_URL=http://localhost:8000
│   └── src/
│       ├── types/recipe.ts            # Exact TS mirror of Section 4
│       ├── lib/api.ts                 # Typed fetch wrapper
│       ├── app/
│       │   ├── page.tsx               # Warm Winter Landing + Upload Dropzone + Demo Cards
│       │   ├── jobs/[id]/page.tsx     # Live AWS Pipeline Visualizer (Transcribe -> Strands)
│       │   └── recipes/[id]/page.tsx  # Main Workspace (Video + Andaaz Decoder + Steps + Cook-Along)
│       └── components/
│           ├── VideoPlayerSync.tsx    # HTML5 video with clickable cue markers on timeline
│           ├── AndaazDecoderPanel.tsx # "Thoda sa" -> 3-Frame Burst -> Calibrated Amount + Override
│           ├── VisualCheckpointCard.tsx # "Look for this" frame + mistake warning
│           ├── IngredientScaler.tsx   # Scales calibrated amounts (2x, 4x, 6x servings)
│           ├── CookAlongDrawer.tsx    # Full-screen beginner mode + timers + Ask Dadi chat
│           └── PipelineStepper.tsx    # Real-time AWS stage badges (S3, Transcribe, Strands, Bedrock)
└── README.md                          # Architecture diagram, AWS setup, local run guide
```

## 8. Frontend UX & Visual Direction (Judge-Ready Polish)

* **Visual Aesthetic:** Warm Indian Winter Kitchen Editorial — warm parchment background (`#FBF7F0`), deep terracotta/halwa-carrot accent (`#C84B31`), saffron gold highlights (`#D9822B`), cardamom green confidence badges (`#2E6F40`), charcoal ink text (`#1F1A17`). Clean serif headings (`Fraunces` or `Playfair Display`) paired with crisp sans-serif body (`Plus Jakarta Sans` / `Inter`).
* **Signature 3-Screen Demo Flow (Fits Under 3 Minutes):**
  1. **Upload / Instant Demo:** Drop a raw phone video of *Gajar Ka Halwa* (with Hindi/Hinglish audio) OR click **"Try Dadi's Gajar Ka Halwa"**.
  2. **Live AWS Pipeline View:** Watch S3 upload -> Amazon Transcribe (`hi-IN` + `en-IN`) -> Strands Cue Extractor -> FFmpeg 3-Frame Burst -> Strands Vision Calibrator (Bedrock Nova Pro) -> Recipe Architect tick green with live logs and elapsed milliseconds.
  3. **Interactive Recipe Workspace:**
     * **Left Column:** Synced Video Player with clickable colored cue markers on the scrub bar + **Calibrated Ingredients** (showing Dadi's original phrase struck/subtitled next to the exact measurement + serving scaler).
     * **Right Column (Tabs):**
       * **Tab 1 — Andaaz Decoder:** Every *"thoda sa"* / *"andaze se"* moment with its 3-frame micro-burst strip, visual reasoning, confidence pill (`High` / `Medium` / `Needs Confirmation`), and 1-click inline edit.
       * **Tab 2 — Beginner Steps & Visual Checkpoints:** Step cards with embedded "Should look like this" pan frame, heat badge, aroma/sound cue, and "Common Mistake" callout.
       * **Tab 3 — Cook-Along Mode:** Distraction-free big-text step view with built-in countdown timers + **"Ask Dadi's Notes"** Strands chat.

## 9. Team of 2 Split & 4-Day Execution Plan (Dec 17–20, 2026)

| Role | Ownership |
| :--- | :--- |
| **Member A (Cloud, Pipeline & Agents)** | AWS setup (IAM, S3, Transcribe, DynamoDB, Bedrock Nova Pro), FastAPI backend, FFmpeg frame extractor, all 4 Strands Agents, backend deployment |
| **Member B (Frontend, Sync UX & Demo)** | Next.js UI, Warm Winter Design System, VideoPlayerSync with cue markers, Andaaz Decoder cards, Cook-Along Mode, sample kitchen video recording/sourcing, 3-min demo video editing |

### Day-by-Day Milestones

* **Day 1 — Thu, Dec 17 (Foundation & AWS Proof-of-Life):**
  * Create GitHub repo, commit `docs/SSOT.md`, provision S3 bucket + DynamoDB table (`AndaazSeJobs`) + IAM user + verify Bedrock `us.amazon.nova-pro-v1:0` access in `us-east-1`.
  * Member A builds `s3_service.py`, `transcribe_service.py`, `video_service.py` and tests on a 90-second Hindi/Hinglish cooking clip. Member B scaffolds Next.js app, design tokens, Upload screen, and Pipeline Stepper using mocked JSON from Section 4.
  * Member A builds `CueExtractorAgent` + `VisionCalibratorAgent` in Strands and verifies real JSON output on the 90-second clip.
* **Day 2 — Fri, Dec 18 (End-to-End Integration):**
  * Morning: Member A finishes `RecipeArchitectAgent`, `orchestrator.py`, and all REST endpoints. Member B finishes Recipe Workspace (`VideoPlayerSync`, `AndaazDecoderPanel`, `VisualCheckpointCard`).
  * Evening: Connect real frontend to real backend. Run 2 real winter cooking videos (*Gajar Ka Halwa* + *Masala Chai / Adrak Kadha*) end-to-end. Fix timestamp drift or JSON parsing edge cases.
* **Day 3 — Sat, Dec 19 (Standout Polish & Cloud Deploy):**
  * Morning: Add `CookAlongAgent` chat drawer, Serving Scaler, and Human-in-the-Loop confidence override (`PATCH /cues/{cue_id}`).
  * Afternoon: Deploy Frontend to **AWS Amplify** and Backend to **EC2 `t3.medium` / App Runner** (with FFmpeg installed). Seed 1–2 pre-processed golden recipes in S3/DynamoDB so judges can test immediately without waiting 90s for Transcribe.
  * Night: Freeze features. Write crisp `README.md` with architecture diagram and AWS service breakdown.
* **Day 4 — Sun, Dec 20 (Demo Video & Submission — Hard Cutoff: Midnight IST):**
  * Morning: Record crisp **2:45 demo video** (30s relatable winter hook + 1:30 live product walkthrough showing real AWS S3/Transcribe/Strands pipeline & "thoda sa" 3-frame decoding + 30s architecture & Cook-Along mode + 15s impact).
  * Evening: Submit by **9:00 PM IST** (3-hour buffer before midnight deadline). Double-check public GitHub repo, working Amplify URL, and AWS Builder Center student verification for both teammates.

## 10. Operating Protocol for ChatGPT Astra (Copy-Paste Header)

Whenever you prompt ChatGPT Astra to write code for a module, attach `docs/SSOT.md` and prefix your prompt with this invariant rule block:

```text
Follow docs/SSOT.md strictly as the Single Source of Truth.
1. Match all Pydantic models, TypeScript interfaces, and REST endpoint paths verbatim.
2. For AWS Transcribe, use IdentifyMultipleLanguages=True with LanguageOptions=['hi-IN', 'en-IN'] and NEVER pass LanguageCode alongside it.
3. For AWS Strands Agents, use `from strands import Agent, tool` and `from strands.models import BedrockModel` with `us.amazon.nova-pro-v1:0` and Bedrock Converse multimodal image blocks `{"image": {"format": "jpeg", "source": {"bytes": ...}}}`.
4. Never hardcode AWS keys; load all config from environment variables via app/config.py.
5. Keep code modular, typed, and immediately runnable with zero placeholder TODOs in core logic.
```
