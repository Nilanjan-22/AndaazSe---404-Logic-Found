# Andaaz Se

**Turn unstructured Hinglish & Hindi home-cooking videos into calibrated, repeatable, step-by-step recipes grounded in video frames.**

Indian home cooking lives in intuitive phrases like *"thoda sa tel,"* *"ek chutki haldi,"* *"andaaze se,"* and *"ghee chhod de."* **Andaaz Se** preserves the warmth of family cooking while giving first-time cooks exact kitchen measurements, visual micro-burst evidence, dynamic serving scaling, and a recipe-grounded Cook-Along assistant.

---

## Key Features

* **Live Video-to-Recipe Pipeline:** Uploads cooking videos to Amazon S3 and streams real-time progress across every stage (`QUEUED` → `UPLOADING` → `TRANSCRIBING` → `DETECTING_CUES` → `EXTRACTING_FRAMES` → `CALIBRATING_VISION` → `SYNTHESIZING_RECIPE` → `COMPLETED`) backed by DynamoDB.
* **Synced Video Player & Bilingual Transcript:** Sticky video player with confidence-coded timeline markers and timestamp-linked original/English transcript segments.
* **Andaaz Decoder (Visual Evidence):** Detects vague quantity, visual doneness, and technique/gesture cues, extracts 3-frame micro-bursts (*before*, *exact*, *after*) with FFmpeg, calibrates concrete measurements with confidence levels (`high` / `medium` / `low`), and supports lightbox frame zoom + one-click timestamp jumping.
* **Calibrated Ingredients & Servings Scaler:** Dynamically rescales numeric quantities into clean kitchen fractions across `2`, `4`, `6`, and `8` servings. Includes inline **Adjust** overrides for *any* ingredient (cue-linked or spoken), persisted directly to S3 and DynamoDB with automatic Decoder synchronization and optional device-local notes.
* **Step-by-Step Guide & Visual Checkpoints:** Structured instructions featuring heat levels, estimated durations, family tips, sensory checkpoints (*what to look for*, *what to smell or hear*), and rookie-mistake warnings.
* **Cook-Along Assistant:** Step-aware Q&A drawer grounded in the decoded recipe artifact and full transcript, answering substitution and troubleshooting questions with direct timestamp links.
* **Decoded Family Recipes Gallery:** Persistent recipe library backed by S3 and DynamoDB, complete with safe cascading deletion and an instant sample recipe (*Gajar Ka Halwa*).

---

## System Architecture

```mermaid
flowchart LR
    subgraph Client["Frontend (Next.js 16 + TypeScript + Tailwind CSS)"]
        UI["Upload & Pipeline Stepper"]
        WS["Recipe Workspace\n(Player · Decoder · Scaler · Steps)"]
        CA["Cook-Along Drawer"]
    end

    subgraph API["Backend (FastAPI + Python 3.12)"]
        Router["REST API Routers\n/api/jobs · /api/recipes"]
        Orch["Pipeline Orchestrator"]
        FF["FFmpeg / FFprobe\nMicro-Burst Frame Extractor"]
        Norm["English & Phonetic\nMeasurement Normalizer"]
        subgraph Agents["AWS Strands Multi-Agent Layer"]
            A1["Cue Extractor Agent"]
            A2["Vision Calibrator Agent"]
            A3["Recipe Synthesizer Agent"]
            A4["Cook-Along Agent"]
        end
        ClientFactory["Provider-Agnostic Model Client\n(bedrock_client.py)"]
    end

    subgraph AWS["AWS Cloud Services"]
        S3["Amazon S3\nVideos · Keyframes · Recipe JSON"]
        DDB["Amazon DynamoDB\nJob State · Stage Logs · Pointers"]
        TR["Amazon Transcribe\nHinglish / Hindi Speech-to-Text"]
    end

    subgraph Models["Multimodal LLM Inference"]
        Gem["Gemini 3.5 Flash Lite\n(Active: MODEL_PROVIDER=gemini)"]
        Bed["Amazon Bedrock Nova Pro\n(Supported: MODEL_PROVIDER=bedrock)"]
    end

    UI -->|Upload / Poll Status| Router
    WS -->|Fetch / Edit Ingredients / Delete| Router
    CA -->|Ask Question + Step| Router

    Router --> Orch
    Router --> A4
    Router <--> S3
    Router <--> DDB

    Orch --> S3
    Orch --> DDB
    Orch --> TR
    Orch --> FF
    Orch --> A1 --> A2 --> A3
    A2 --> Norm
    A3 --> Norm

    A1 & A2 & A3 & A4 --> ClientFactory
    ClientFactory -->|Active| Gem
    ClientFactory -.->|Switchable| Bed
```

---

## End-to-End Processing Pipeline

```mermaid
sequenceDiagram
    actor User
    participant FE as Next.js Frontend
    participant BE as FastAPI Backend
    participant S3 as Amazon S3
    participant DDB as Amazon DynamoDB
    participant TR as Amazon Transcribe
    participant FF as FFmpeg
    participant LLM as Strands Agents + Vision LLM

    User->>FE: Upload cooking video + dish hint
    FE->>BE: POST /api/jobs/upload
    BE->>S3: Store raw video
    BE->>DDB: Create job record (QUEUED / UPLOADING)
    BE-->>FE: Return { job_id, stage }

    loop Live Pipeline Polling
        FE->>BE: GET /api/jobs/{job_id}/status
        BE->>DDB: Read stage, progress %, logs
        BE-->>FE: Return JobStatusResponse
    end

    BE->>TR: Transcribe Hindi / Hinglish audio with timestamps
    TR-->>BE: Timestamped transcript segments
    BE->>LLM: Cue Extractor Agent (identify vague measures & tips)
    LLM-->>BE: Structured candidate cues
    BE->>FF: Extract 3-frame micro-bursts around each cue timestamp
    FF-->>BE: Before / exact / after frames
    BE->>S3: Upload keyframe bursts
    BE->>LLM: Vision Calibrator Agent (inspect frames + captions)
    LLM-->>BE: Calibrated measurements + confidence scores
    BE->>LLM: Recipe Synthesizer Agent (ingredients, steps, checkpoints)
    LLM-->>BE: Complete RecipeArtifact JSON
    BE->>S3: Save recipes/{job_id}.json
    BE->>DDB: Mark COMPLETED + recipe pointer

    User->>FE: Open Recipe Workspace
    FE->>BE: GET /api/recipes/{job_id}
    BE->>S3: Load JSON + refresh presigned URLs
    BE-->>FE: Render Player, Decoder, Scaler & Steps

    User->>FE: Adjust ingredient quantity
    FE->>BE: PATCH /api/recipes/{job_id}/ingredients/{index}
    BE->>S3: Optimistic ETag JSON update
    BE->>DDB: Update recipe pointer
    BE-->>FE: Synced RecipeArtifact
```

---

## Multi-Agent & Normalization Layer

| Component | Responsibility |
| :--- | :--- |
| **Cue Extractor Agent** | Scans timestamped Hinglish transcripts to locate vague quantities (*"thoda sa"*, *"ek katori"*), visual doneness states, and technique warnings. |
| **Vision Calibrator Agent** | Evaluates 3-frame FFmpeg micro-bursts (and any burned-in captions) to estimate concrete measurements, assign confidence levels, and explain uncertainty. |
| **Recipe Synthesizer Agent** | Compiles deduplicated calibrated ingredients, ordered steps with heat levels/durations, and visual/sensory checkpoints with rookie-mistake warnings. |
| **Cook-Along Agent** | Answers real-time cooking questions grounded in the recipe JSON, current step, and transcript, returning a clickable `referenced_timestamp_sec`. |
| **English & Phonetic Normalizer** | Standardizes kitchen units, ASCII fractions, Romanized culinary terms, and phonetic/spelling ingredient deduplication (e.g., `"Besil"` → `"Basil"`, `"Origano"` → `"Oregano"`). |

---

## Tech Stack

* **Frontend:** Next.js 16 (App Router), React, TypeScript, Tailwind CSS, Lucide React
* **Backend:** Python 3.12, FastAPI, Pydantic v2, Uvicorn, Boto3, FFmpeg / FFprobe
* **AWS Services:** Amazon S3, Amazon DynamoDB, Amazon Transcribe, AWS Strands Agents
* **Model Layer:** Provider-agnostic client supporting **Gemini 3.5 Flash Lite** (currently active via `MODEL_PROVIDER=gemini`) and **Amazon Bedrock Nova Pro** (`amazon.nova-pro-v1:0`, switchable via `MODEL_PROVIDER=bedrock`)

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service health check, active AWS region, and configured model metadata. |
| `POST` | `/api/jobs/upload` | Upload a cooking video (`multipart/form-data`) with optional `dish_hint` and `cook_name`. |
| `POST` | `/api/jobs/demo` | Load (or live-rerun) the built-in *Gajar Ka Halwa* sample recipe. |
| `GET` | `/api/jobs/{job_id}/status` | Poll real-time job stage, progress percentage, stage logs, and `recipe_ready` flag. |
| `GET` | `/api/recipes` | List all decoded recipes stored in DynamoDB. |
| `GET` | `/api/recipes/{job_id}` | Fetch a full `RecipeArtifact` with freshly signed S3 URLs for video and evidence frames. |
| `PATCH` | `/api/recipes/{job_id}/cues/{cue_id}` | Override and confirm a decoded cue value, synced to S3 (ETag-checked) and linked ingredients. |
| `PATCH` | `/api/recipes/{job_id}/ingredients/{index}` | Override *any* calibrated ingredient quantity, persisted to S3/DynamoDB and synced to any linked cue. |
| `POST` | `/api/recipes/{job_id}/ask` | Ask the step-aware Cook-Along assistant a question grounded in the recipe and transcript. |
| `DELETE` | `/api/recipes/{job_id}` | Delete recipe media/JSON objects from S3 and remove the job record from DynamoDB. |

---

## Project Structure

```text
jubilant-palm-tree/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   ├── bedrock_client.py         # Provider-agnostic model router (Gemini / Bedrock)
│   │   │   ├── cue_extractor_agent.py    # Vague Hinglish cue detection
│   │   │   ├── vision_calibrator_agent.py# Multimodal frame calibration
│   │   │   ├── recipe_synthesizer_agent.py# Structured recipe & checkpoint synthesis
│   │   │   ├── cook_along_agent.py       # Grounded step-aware Q&A
│   │   │   ├── english.py                # Unit normalization & phonetic ingredient dedup
│   │   │   └── measurements.py           # Fraction & culinary alias parsing
│   │   ├── models/schemas.py             # Pydantic data models
│   │   ├── routers/                      # FastAPI routes (jobs.py, recipes.py)
│   │   ├── services/                     # S3, DynamoDB, Transcribe, FFmpeg, Orchestrator, Store
│   │   ├── config.py                     # Environment settings
│   │   └── main.py                       # FastAPI app entrypoint
│   └── tests/                            # Pytest suite
└── frontend/
    └── src/
        ├── app/
        │   ├── page.tsx                  # Landing page, Uploader & Family Recipe Gallery
        │   └── recipes/[id]/             # Recipe workspace page & styles
        ├── components/                   # VideoPlayerSync, AndaazDecoderPanel, IngredientScaler,
        │                                 # RecipeSteps, CookAlongDrawer, DeleteRecipeButton
        ├── lib/                          # API client (api.ts), display helpers, mock data
        └── types/recipe.ts               # Shared TypeScript interfaces
```

---

## Local Setup & Running

### Prerequisites
* **Python 3.12+**
* **Node.js 20+** & **npm**
* **FFmpeg** & **FFprobe** available on your system `PATH`
* **AWS Credentials** with access to your S3 bucket, DynamoDB table, and Amazon Transcribe
* **Gemini API Key** (for `MODEL_PROVIDER=gemini`) or **Amazon Bedrock Nova Pro** model access (for `MODEL_PROVIDER=bedrock`)

### 1. Clone the Repository
```bash
git clone [https://github.com/Nilanjan-22/jubilant-palm-tree.git](https://github.com/Nilanjan-22/jubilant-palm-tree.git)
cd jubilant-palm-tree
```

### 2. Configure Environment Variables

Create `backend/.env` (never commit secrets):
```env
AWS_REGION=us-east-1
S3_BUCKET=your-s3-bucket-name
DYNAMODB_TABLE=AndaazSeJobs

# Active model provider: "gemini" or "bedrock"
MODEL_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL_ID=gemini-3.5-flash-lite
BEDROCK_MODEL_ID=amazon.nova-pro-v1:0
```

Create `frontend/.env.local`:
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_MOCK_MODE=false
```

### 3. Run the Backend
```bash
python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\Activate.ps1
# Windows (Git Bash):   source .venv/Scripts/activate
# macOS / Linux:        source .venv/bin/activate

pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload --port 8000
```

Verify the API is running:
```bash
curl [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health)
```

### 4. Run the Frontend
In a second terminal:
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` in your browser.

### 5. Run Tests & Type Checks
```bash
# Backend unit tests
pytest backend/tests -v

# Frontend TypeScript check
cd frontend && npx tsc --noEmit
```

---

## Team & Hackathon Disclosure

* **Built by:** Shreelekha Adhikary & Nilanjan De (`Nilanjan-22`) for **AWS Winter Hacks (Dec 17–20, 2026)**.
* **AI Coding Tools Used:** Gemini and ChatGPT/Codex were used during development for architecture brainstorming, code generation, debugging, and documentation review. All cloud infrastructure, integration testing, and final code verification were performed by the team.