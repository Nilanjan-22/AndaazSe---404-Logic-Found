"""Offline integration tests. Run from the repository root with unittest discover -s backend/tests."""
import json
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from strands import Agent

from backend.app.config import settings
from backend.app.main import app
from backend.app.models.schemas import JobStage, JobStatusResponse, RecipeSummary, StageLog
from backend.app.routers import recipes
from backend.app.services import dynamo_service as db, s3_service as s3, transcribe_service as speech


class PipelineTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(settings, "TMP_MEDIA_DIR", str(self.folder / "uploads")))
        stack.enter_context(patch.object(settings, "MODEL_PROVIDER", "gemini"))
        stack.enter_context(patch.object(settings, "GEMINI_API_KEY", "offline-test"))
        self.client = stack.enter_context(TestClient(app))
        self.jobs = {}
        self.storage = {}
        self.gallery = {}
        self.images = []

        def create(job_id, title):
            self.jobs[job_id] = JobStatusResponse(
                job_id=job_id, title=title, stage=JobStage.QUEUED, progress_percent=0,
            )

        def update(job_id, stage, percent, message, duration, error=None):
            job = self.jobs[job_id]
            job.stage, job.progress_percent, job.error_message = stage, percent, error
            job.logs.append(StageLog(stage=stage, message=message, duration_ms=duration, timestamp_iso="now"))

        def pointer(recipe, key):
            self.jobs[recipe.job_id].recipe_ready = True
            self.gallery[recipe.job_id] = RecipeSummary.model_validate(recipe, from_attributes=True)

        def get_job(job_id):
            if job_id in self.jobs:
                return dict(self.jobs[job_id], recipe_s3_key=f"recipes/{job_id}.json")

        def replace(recipe, key, etag):
            self.assertEqual(etag, "v1")
            self.storage[key] = recipe.model_dump(mode="json")

        for module, name, fn in [
            (db, "create_job", create), (db, "update_stage", update),
            (db, "get_job", get_job), (db, "get_job_status", self.jobs.get),
            (db, "save_recipe_pointer", pointer), (db, "list_recipes", lambda: list(self.gallery.values())),
            (s3, "upload_json", lambda data, key: self.storage.update({key: data})),
            (s3, "download_version", lambda key: (self.storage[key], "v1")),
            (s3, "replace_json", replace),
            (s3, "generate_presigned_url", lambda key: "https://signed.example/" + key),
            (s3, "upload_file", lambda path, key, *args: "s3://bucket/" + key),
            (s3, "upload_bytes", lambda data, key, mime: None),
            (speech, "start_job", lambda job_id, uri: job_id),
            (speech, "wait_for_completion", lambda name: {"results": {"items": [
                {"type": "pronunciation", "start_time": "0", "end_time": "1",
                 "alternatives": [{"content": "thoda sa ghee"}], "language_code": "hi-IN"}
            ]}}),
        ]:
            stack.enter_context(patch.object(module, name, fn))

        async def invoke(agent, blocks):
            prompt = agent.system_prompt
            if "Help a beginner" in prompt:
                return json.dumps({"answer": "Use 2 tbsp.", "referenced_timestamps": [12]})
            if "Find prioritized" in prompt:
                return json.dumps([dict(category="vague_quantity", spoken_phrase="thoda sa ghee",
                                        ingredient_or_target="Ghee", timestamp_sec=0.5)])
            if "Inspect the three" in prompt:
                self.images.append([block["image"]["source"]["bytes"] for block in blocks[:-1]])
                return json.dumps(dict(spoken_phrase_english="a little ghee", visual_evidence_note="Spoon",
                                       calibrated_value="1 tbsp", confidence="medium"))
            if "Create a beginner" in prompt:
                return json.dumps(dict(
                    title="Halwa", subtitle="Winter", summary="Cook until glossy", servings=4,
                    prep_time_min=5, cook_time_min=20, difficulty_for_first_timer="Easy",
                    ingredients=[dict(name="Ghee", dadi_phrase="thoda sa", calibrated_quantity="1 tbsp",
                                      cue_id="cue-1", confidence="medium")],
                    steps=[dict(step_number=1, title="Cook", start_sec=0, end_sec=4,
                                instruction="Stir", heat_level="Low", estimated_duration_min=20,
                                checkpoint=dict(label="Glossy", timestamp_sec=0.5, what_to_look_for="Shine",
                                                what_to_smell_or_hear="Sizzle", rookie_mistake_warning="Stir",
                                                frame_s3_key="untrusted"))],
                ))
            raise AssertionError(prompt)

        stack.enter_context(patch.object(Agent, "invoke_async", invoke))

    def test_demo_contract_and_override(self):
        client = self.client
        response = client.post("/api/jobs/demo", json={"sample_id": "gajar-halwa"})
        job = response.json()
        self.assertEqual(job["stage"], "COMPLETED")
        self.assertEqual(set(client.get("/api/recipes").json()[0]),
                         {"job_id", "dish_name", "subtitle", "total_time_min", "created_at_iso"})
        url = "/api/recipes/" + job["job_id"]
        self.assertNotIn("transcript_segments", client.get(url).json())
        update = client.patch(url + "/cues/ghee", json={"override_value": "2 tbsp", "confirmed": True})
        self.assertTrue(update.json()["user_confirmed"])
        self.assertEqual(update.json()["confidence"], "high")
        recipe = client.get(url).json()
        self.assertEqual(next(i for i in recipe["ingredients"] if i.get("cue_id") == "ghee")["base_amount"], 2)
        answer = client.post(url + "/ask", json={"question": "How much ghee?", "current_step": 1})
        self.assertEqual(answer.json(), {"answer": "Use 2 tbsp.", "referenced_timestamp_sec": 12})
        self.assertEqual(client.get("/api/jobs/missing/status").status_code, 404)
        self.assertEqual(client.patch(url + "/cues/ghee", json={"value": "bad"}).status_code, 422)

    def test_ask_provider_failure(self):
        job = self.client.post("/api/jobs/demo").json()
        with patch.object(Agent, "invoke_async", side_effect=RuntimeError("private provider detail")), \
                self.assertLogs(recipes.logger, level="INFO") as logs:
            result = self.client.post(f"/api/recipes/{job['job_id']}/ask",
                                      json={"question": "How much ghee?", "current_step": 1})
        self.assertEqual(result.status_code, 502)
        self.assertIn("Cook-Along", result.json()["detail"])
        self.assertNotIn("private provider detail", result.text)
        self.assertIn("started", logs.output[0])
        self.assertIn("model failed", logs.output[-1])

    def test_ask_timeout_while_provider_blocks(self):
        job = self.client.post("/api/jobs/demo").json()
        release = Event()

        async def blocked(*args):
            # Simulate a synchronous SDK operation inside an async provider.
            release.wait(2)
            return '{"answer":"Ready","referenced_timestamp_sec":12}'

        with patch.object(recipes, "ASK_TIMEOUT_SECONDS", 0.1), \
                patch.object(recipes.CookAlongAgent, "ask", blocked), \
                self.assertLogs(recipes.logger, level="ERROR"):
            try:
                result = self.client.post(f"/api/recipes/{job['job_id']}/ask",
                                          json={"question": "Ready?", "current_step": 1})
                self.assertEqual(result.status_code, 504)
                self.assertIn("too long", result.json()["detail"])
            finally:
                release.set()

    def test_pipeline(self):
        path = self.folder / "test clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=128x72:d=4",
                        "-f", "lavfi", "-i", "sine=duration=4", str(path)], check=True)
        result = self.client.post("/api/jobs/upload", files={"file": (path.name, path.read_bytes())})
        self.assertEqual(result.status_code, 202)
        job_id = result.json()["job_id"]
        status = self.client.get(f"/api/jobs/{job_id}/status").json()
        self.assertEqual(status["stage"], "COMPLETED", status)
        self.assertEqual([log["stage"] for log in status["logs"]], list(JobStage)[1:-1])
        self.assertTrue(all(log["duration_ms"] >= 0 for log in status["logs"]))
        self.assertEqual(len(self.images), 3)
        for burst in self.images:
            self.assertEqual(len(burst), 3)
            self.assertTrue(all(data.startswith(b"\xff\xd8") for data in burst))
        recipe = self.client.get(f"/api/recipes/{job_id}").json()
        self.assertTrue(recipe["steps"][0]["checkpoint"]["frame_presigned_url"].startswith(
            f"https://signed.example/frames/{job_id}/"))
        self.assertNotIn("https://signed", json.dumps(self.storage))
        self.assertEqual(self.storage[f"recipes/{job_id}.json"]["prep_time_min"], 5)
        self.assertNotIn("prep_time_min", recipe)
        self.assertFalse(list((self.folder / "uploads").iterdir()))

    def test_live_demo_and_mov(self):
        path = self.folder / "sample.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=128x72:d=4",
                        "-f", "lavfi", "-i", "sine=duration=4", str(path)], check=True)

        def download(key, target):
            self.assertEqual(key, "uploads/demo-gajar-halwa.mp4")
            target.write_bytes(path.read_bytes())

        with patch.object(s3, "download_file", download):
            response = self.client.post("/api/jobs/demo", json={"live_rerun": True})
        self.assertEqual(response.json()["stage"], "QUEUED")
        self.assertEqual(self.jobs[response.json()["job_id"]].stage, JobStage.COMPLETED)
        mov = self.folder / "sample.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-c", "copy", str(mov)], check=True)
        with patch.object(speech, "start_job", return_value="test") as start:
            result = self.client.post("/api/jobs/upload", files={"file": ("family.MOV", mov.read_bytes())})
        self.assertTrue(start.call_args.args[1].endswith(".flac"))
        self.assertEqual(self.jobs[result.json()["job_id"]].stage, JobStage.COMPLETED)
        self.assertFalse(list((self.folder / "uploads").iterdir()))

    def test_failure_cleanup(self):
        result = self.client.post("/api/jobs/upload", files={"file": ("bad.mp4", b"invalid")})
        job = self.jobs[result.json()["job_id"]]
        self.assertEqual(job.stage, JobStage.FAILED)
        self.assertTrue(job.error_message)
        self.assertFalse(list((self.folder / "uploads").iterdir()))
        self.assertEqual(self.client.post("/api/jobs/upload", files={"file": ("bad.txt", b"x")}).status_code, 415)
