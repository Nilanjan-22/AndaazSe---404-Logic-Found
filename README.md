# Andaaz Se

**Turn unstructured Hinglish Indian home-cooking videos into calibrated, step-by-step recipes grounded directly in the video frames and spoken narration.**

Real Indian home-cooking videos—whether recorded by family or shared on YouTube—rely on intuition: *"thoda sa pani"*, *"swad anusaar namak"*, *"halka sa tel"*, or *"guess the water by andaaza."* **Andaaz Se** uses **AWS Strands Agents**, **Amazon Transcribe**, **Amazon S3**, **Amazon DynamoDB**, **FFmpeg**, and multimodal vision inference to decode vague quantities, capture visual checkpoints, and give beginner cooks a step-aware **Cook-Along** assistant that never hallucinates.

---

## Demo Video

[![Watch the Andaaz Se 3-Minute Demo](https://img.youtube.com/vi/-QWVsDF2AVA/hqdefault.jpg)](https://youtu.be/-QWVsDF2AVA)

**Watch the full 3-minute walkthrough on YouTube:** [https://youtu.be/-QWVsDF2AVA](https://youtu.be/-QWVsDF2AVA)

---

## Who It's Built For

* **Beginner cooks, students, and young professionals living away from home** who want to cook real Indian dishes from family or Hinglish YouTube videos without guessing measurements.
* **Families preserving home recipes** who want unstructured spoken videos transformed into repeatable, measurable, and shareable recipe cards.

---

## Key Features

* **Andaaz Decoder (Visual Calibration):** Detects vague Hinglish quantity and technique cues, extracts 3-frame **FFmpeg** micro-bursts around each timestamp, and uses multimodal vision inference to estimate concrete kitchen measures with confidence scores, zoomable frame evidence, and one-click **Jump to moment** playback.
* **Synced Video Player & Bilingual Transcript:** Sticky video player with confidence-coded timeline markers paired with a searchable transcript toggleable between **Translated**, **Original**, and **Both**.
* **Calibrated Ingredients & Live Scaling:** Automatically rescales numeric measurements into clean kitchen fractions across serving sizes (`2` / `4` / `6`). Clicking **Adjust** lets you override any ingredient with personal notes—persisting changes back to **Amazon S3** and **DynamoDB** while syncing a **Verified by you** badge in the Decoder.
* **Visual Checkpoints & Rookie-Mistake Warnings:** Every step highlights heat level, timing, sensory states, and spoken tips from the cook (such as preventing lumps or letting the underside crisp on low flame before flipping).
* **Grounded Cook-Along Agent:** Step-aware Q&A grounded in both the calibrated recipe artifact and the full timestamped transcript. Answers return clickable `MM:SS` video jump links to the cook's exact words—and when a question isn't covered in the video, the agent transparently states so before providing recipe-aware **`General guidance:`** without hallucinating.
* **Persistent Family Recipe Gallery:** Stores one clean entry per decoded dish in **S3** and **DynamoDB** so your family library stays organized and ready whenever you cook again.

---

## System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend (Next.js · TypeScript · Tailwind CSS)"]
        UI["Upload & Live Pipeline Stepper"]
        Workspace["Recipe Workspace (Player · Transcript · Andaaz Decoder · Scaler)"]
        Chat["Ask Cook-Along Drawer"]
        Gallery["Decoded Family Recipes Gallery"]
    end

    subgraph Backend["Backend (FastAPI · Python · FFmpeg)"]
        API["REST API Routers (/api/jobs, /api/recipes)"]
        Orchestrator["AWS Strands Multi-Agent Orchestrator"]
        Extractor["Cue Extractor Agent"]
        Vision["Vision Calibrator Agent"]
        Synth["Recipe Synthesizer Agent"]
        CookAlong["Cook-Along Q&A Agent"]
        FFmpeg["FFmpeg / FFprobe (3-Frame Micro-Bursts)"]
    end

    subgraph AWS["AWS Cloud Services (ap-southeast-2)"]
        S3[("Amazon S3\nRaw Videos · Keyframes · Recipe JSON")]
        DDB[("Amazon DynamoDB\nAndaazSeJobs State & Gallery")]
        Transcribe["Amazon Transcribe\nHinglish Timestamped Speech"]
    end

    subgraph Models["Provider-Agnostic Multimodal LLM Layer"]
        Gemini["Gemini 3.5 Flash Lite (Active)"]
        Bedrock["Amazon Bedrock Nova Pro (Switchable)"]
    end

    UI --> API
    Workspace --> API
    Chat --> API
    Gallery --> API

    API --> S3
    API --> DDB
    API --> Orchestrator
    API --> CookAlong

    Orchestrator --> Transcribe
    Orchestrator --> Extractor
    Orchestrator --> FFmpeg
    FFmpeg --> S3
    Orchestrator --> Vision
    Orchestrator --> Synth

    Extractor --> Models
    Vision --> Models
    Synth --> Models
    CookAlong --> Models
    Vision -. "Keyframes" .-> S3
    Synth --> S3
    Orchestrator --> DDB
```

---

## End-to-End Pipeline Flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Next as Next.js Frontend
    participant API as FastAPI + Strands
    participant S3 as Amazon S3
    participant DDB as Amazon DynamoDB
    participant TR as Amazon Transcribe
    participant LLM as Multimodal LLM (Gemini / Bedrock)

    User->>Next: Upload Hinglish cooking video
    Next->>API: POST /api/jobs/upload
    API->>S3: Upload raw video (videos/)
    API->>DDB: Create job record (UPLOADED)
    API-->>Next: Return job_id (live stepper starts polling)

    API->>TR: Start Hinglish transcription job
    TR-->>API: Timestamped transcript segments
    API->>DDB: Update stage (TRANSCRIBED)

    API->>LLM: Cue Extractor flags vague quantities & visual cues
    API->>API: FFmpeg extracts 3-frame micro-bursts per cue
    API->>S3: Upload keyframes (frames/)
    API->>LLM: Vision Calibrator inspects micro-bursts & estimates measures
    API->>LLM: Recipe Synthesizer builds calibrated steps & checkpoints

    API->>S3: Save recipe artifact (recipes/{job_id}.json)
    API->>DDB: Mark job READY (progress_percent = 100)
    Next->>API: Fetch workspace & render Recipe + Decoder

    User->>Next: Ask question in Cook-Along (current_step)
    Next->>API: POST /api/recipes/{job_id}/ask
    API->>LLM: Ground answer on full transcript + recipe artifact
    LLM-->>API: Timestamped answer or General guidance
    API-->>Next: Display reply with clickable MM:SS jump button
```

---

## Live AWS Deployment Proof (`ap-southeast-2`)

| Amazon S3 (`recipes/` JSON Artifacts) | Amazon DynamoDB (`AndaazSeJobs` Live Pipeline State) |
| :---: | :---: |
| ![Amazon S3 Recipe Artifacts](docs/screenshots/s3-recipes.jpeg) | ![Amazon DynamoDB Jobs Table](docs/screenshots/dynamodb-jobs.jpeg) |

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js, React, TypeScript, Tailwind CSS |
| **Backend & Media** | FastAPI, Python, Pydantic, FFmpeg / FFprobe |
| **Agent Orchestration** | AWS Strands Agents (Cue Extractor, Vision Calibrator, Recipe Synthesizer, Cook-Along Agent) |
| **AWS Services (`ap-southeast-2`)** | Amazon S3 (`andaaz-se-media-sn24-2026`), Amazon DynamoDB (`AndaazSeJobs`), Amazon Transcribe |
| **Multimodal AI Layer** | Gemini 3.5 Flash Lite *(active live deployment)* & Amazon Bedrock Nova Pro *(provider-agnostic switchable config)* |

---

## Repository Structure

```text
jubilant-palm-tree/
├── backend/
│   ├── app/
│   │   ├── agents/          # AWS Strands agents (cue extractor, vision calibrator, synthesizer, cook_along_agent.py)
│   │   ├── models/          # Pydantic schemas for jobs, cues, recipes, and Q&A
│   │   ├── routers/         # FastAPI endpoints (jobs.py, recipes.py, health)
│   │   ├── services/        # S3, DynamoDB, Amazon Transcribe, and FFmpeg helpers
│   │   └── main.py          # FastAPI entrypoint
│   └── tests/               # Backend unit and integration tests
├── frontend/
│   └── src/
│       ├── app/             # Next.js App Router pages & layout
│       └── components/      # PipelineStepper, Andaaz Decoder, Transcript, Scaler, Cook-Along drawer
├── docs/
│   └── screenshots/         # Live AWS S3 and DynamoDB deployment proof
└── README.md
```

---

## Core API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service health and active provider status |
| `POST` | `/api/jobs/upload` | Upload cooking video to S3 and trigger the async Strands pipeline |
| `POST` | `/api/jobs/demo` | Load or run a bundled sample recipe job |
| `GET` | `/api/jobs/{job_id}/status` | Poll live DynamoDB pipeline stage, logs, and progress percentage |
| `GET` | `/api/recipes` | List all decoded recipes persisted in the family gallery |
| `GET` | `/api/recipes/{job_id}` | Fetch calibrated recipe JSON, presigned video/frame URLs, and transcript |
| `PATCH` | `/api/recipes/{job_id}/ingredients` | Persist user `Adjust` overrides back to S3 and DynamoDB |
| `POST` | `/api/recipes/{job_id}/ask` | Step-aware, transcript-grounded Cook-Along Q&A with timestamp citations |
| `DELETE` | `/api/recipes/{job_id}` | Remove a saved recipe entry from the gallery |

---

## Local Setup & Running

### Prerequisites
* **Python 3.11+** and **Node.js 20+**
* **FFmpeg** and **FFprobe** installed on your `PATH`
* An **AWS account** with credentials configured (`aws configure` or environment variables) plus:
  * An **Amazon S3** bucket in `ap-southeast-2`
  * An **Amazon DynamoDB** table named `AndaazSeJobs` (partition key `job_id` as String)
  * IAM permissions for S3, DynamoDB, and Amazon Transcribe (plus Bedrock if using `MODEL_PROVIDER=bedrock`)
* A **Gemini API key** (for `MODEL_PROVIDER=gemini`)

### 1. Configure Environment Variables

Create `backend/.env`:

```env
AWS_REGION=ap-southeast-2
S3_BUCKET=your-s3-bucket-name
DYNAMODB_TABLE=AndaazSeJobs

# Active provider: "gemini" or "bedrock"
MODEL_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL_ID=gemini-3.5-flash-lite
BEDROCK_MODEL_ID=us.amazon.nova-pro-v1:0
```

Create `frontend/.env.local` (if overriding the default local API URL):

```env
NEXT_PUBLIC_API_BASE_URL=[http://127.0.0.1:8000](http://127.0.0.1:8000)
```

### 2. Run the Backend

```bash
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash: source .venv/Scripts/activate
pip install -r backend/requirements.txt

cd backend
uvicorn app.main:app --reload --port 8000
```

Run backend tests:

```bash
pytest backend/tests -v
```

### 3. Run the Frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) to upload a cooking video or explore decoded recipes.

---

## Built With AI Transparency

Architecture planning, debugging, and iterative development were accelerated with AI coding assistants alongside hands-on engineering, testing, and AWS cloud integration by the team.

---

## Team

Built for **AWS Winter Hacks 2026** by **Shreelekha Adhikary** and **Nilanjan De**.