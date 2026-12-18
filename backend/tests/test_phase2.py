"""Offline integration tests. Run from the repository root with unittest discover -s backend/tests."""
import asyncio
import json
import subprocess
import tempfile
import unittest
from io import BytesIO
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image
from fastapi.testclient import TestClient
from strands import Agent

from backend.app.agents.english import english_payload, phonetic_ingredient_key
from backend.app.agents.cue_extractor_agent import CueExtractorAgent
from backend.app.agents.recipe_architect_agent import IngredientDraft, RecipeArchitectAgent, RecipeDraft, _resolve_ingredients
from backend.app.agents.structured import coerce_payload, generate
from backend.app.agents.bedrock_client import get_model
from strands.types.exceptions import MaxTokensReachedException
from backend.app.agents.vision_calibrator_agent import QuantityCalibration, VisionCalibratorAgent
from backend.app.config import settings
from backend.app.main import app
from backend.app.models.schemas import JobStage, JobStatusResponse, RecipeSummary, StageLog
from backend.app.routers import recipes
from backend.app.services import dynamo_service as db, s3_service as s3, transcribe_service as speech
from backend.app.services import orchestrator
from backend.app.services.video_processor import extract_micro_burst


def ocr_response(size, rows=()):
    result = [dict(subtitle_text=None, ingredient=None, quantity=None) | row for row in rows]
    covered = {row["frame_index"] for row in result}
    result.extend(dict(frame_index=i, subtitle_text=None, ingredient=None, quantity=None)
                  for i in range(size) if i not in covered)
    return json.dumps(result)


@pytest.mark.parametrize("duration,count", [(10, 5), (30, 12), (35, 12), (240, 12)])
def test_bounded_subtitle_sweep(duration, count):
    with patch("backend.app.services.video_processor._frame", side_effect=lambda _, t, w, q: (t, b"jpg")) as frame:
        frames = orchestrator.extract_subtitle_sweep("video.mp4", duration)
    assert [t for t, _ in frames] == [i * max(2, duration / 12) for i in range(count)]
    assert all(call.args[2:] == (1080, 100) for call in frame.call_args_list)


def test_dense_sweep_segment_aliases_and_shared_frame_limit():
    segments = [
        dict(start=1, end=2, text="haldi"),
        dict(start=6, end=7, text="गरम मसाला"),
        dict(start=18, end=21, text="chole masala"),
    ]
    spans = orchestrator.mention_spans(
        ["Turmeric Powder", "Garam Masala", "Chickpeas Masala"], [], [], segments,
    )
    assert spans == [(1, 2), (6, 7), (18, 21)]
    with patch("backend.app.services.video_processor._frame", side_effect=lambda _, t, w, q: (t, b"jpg")):
        frames = orchestrator.extract_dense_sweep("video.mp4", 22, spans)
    assert [t for t, _ in frames] == [0.5 + i * 0.5 for i in range(10)] + [17.5, 18.5]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("first", "second", "canonical"), [
    ("Pyaj", "Pyaaj", "onion"),
    ("Kali Mirch", "Kaali Mirch", "black pepper"),
    ("Makkhan", "Makhan", "butter"),
])
def test_phonetic_merge_keeps_measured_row_and_cue(reverse, first, second, canonical):
    assert phonetic_ingredient_key(first) == phonetic_ingredient_key(second) == canonical
    items = [
        IngredientDraft(name=first, dadi_phrase="Add", confidence="high", calibrated_quantity="as needed"),
        IngredientDraft(name=second, dadi_phrase="Add some", confidence="medium", calibrated_quantity="1/2 cup",
                        cue_id="cue-1"),
    ]
    if reverse:
        items.reverse()
    _resolve_ingredients(items, [], "")
    item, = items
    assert (item.name, item.display_quantity, item.quantity, item.unit) == (second, "1/2 cup", 0.5, "cup")
    assert (item.cue_id, item.dadi_phrase) == ("cue-1", "Add some")


def test_phonetic_aliases_preserve_distinct_ingredients():
    for name, canonical in [
        ("Kaali-Mirchi (ground)", "black pepper"), ("Dhania", "coriander leaves"),
        ("Haree Mirchhi", "green chili"), ("Pyaazz", "onion"), ("Chhole Masala", "chole masala"),
        ("Nammak", "salt"), ("Aadrak", "ginger"), ("Haldi", "turmeric powder"),
    ]:
        assert phonetic_ingredient_key(name) == canonical
    assert phonetic_ingredient_key("Dhania Powder") != phonetic_ingredient_key("Dhania")
    assert phonetic_ingredient_key("Chole") != phonetic_ingredient_key("Chole Masala")


def test_alias_dedup_prefers_concrete_amount_and_separates_coriander_powder():
    items = [IngredientDraft(name=name, dadi_phrase="Add", confidence="low", calibrated_quantity=amount)
             for name, amount in [
                 ("Dhaniya", "as needed"), ("Fresh Coriander", "1 cup"), ("Coriander", "as needed"),
                 ("Coriander Leaves", "as needed"), ("Coriander Powder", "as needed"),
                 ("Curd", "as needed"), ("Dahi", "1/2 cup"), ("Curd (Yogurt)", "as needed"),
             ]]
    _resolve_ingredients(items, [], "Add 2 tsp coriander powder")
    assert [(item.name, item.display_quantity) for item in items] == [
        ("Fresh Coriander", "1 cup"), ("Coriander Powder", "2 tsp"), ("Dahi", "1/2 cup"),
    ]


def test_english_labels_keep_raw_transcript():
    raw = "adrak and hari mirch"
    data = english_payload({"transcript": [{"original_text": raw, "translated_text": raw}],
                            "cues": [{"target_ingredient": "adrak"}, {"target_ingredient": "hari mirch"}]})
    assert data["transcript"][0]["original_text"] == raw
    assert data["transcript"][0]["translated_text"].lower() == "ginger and green chili"
    assert [cue["target_ingredient"].lower() for cue in data["cues"]] == ["ginger", "green chili"]


def test_transcript_only_preserves_original_language():
    raw = "  और पानी १ कप! "
    rows = speech.source_segments({"results": {"audio_segments": [
        {"start_time": "1", "end_time": "3", "transcript": raw},
    ]}}, [])
    assert rows[0]["text"] == raw
    output = english_payload({
        "transcript": [{"original_text": raw, "translated_text": "Add १ कप पानी", "text": "Add पानी"}],
        "ingredients": [{"name": "हल्दी"}], "steps": [{"instruction": "Add नमक"}],
        "cues": [{"target_ingredient": "तेल"}],
    })
    assert output["transcript"][0].pop("original_text") == raw
    assert output["transcript"][0]["translated_text"] == "Add 1 cup water"
    assert json.dumps(output, ensure_ascii=False).isascii()
    assert english_payload({"cues": [{"original_text": "पकाएं"}]})["cues"][0]["original_text"] == "cook"


@pytest.mark.parametrize("echo", [RecipeDraft.model_json_schema(), {"type": "object", "properties": {}}])
def test_recipe_schema_echo_retries_with_populated_data_guidance(echo, caplog):
    recipe = dict(
        title="Jeera Rice", subtitle="Simple cumin rice", summary="Stir cumin into cooked rice.",
        servings=2, prep_time_min=2, cook_time_min=5, difficulty_for_first_timer="Easy",
        ingredients=[dict(name="Jeera", dadi_phrase="Add cumin", calibrated_quantity="1 tsp", confidence="high")],
        steps=[dict(step_number=1, title="Toast", start_sec=0, end_sec=10, instruction="Toast the cumin.",
                    heat_level="Low", estimated_duration_min=1)],
    )
    agent = SimpleNamespace(invoke_async=AsyncMock(side_effect=[json.dumps(echo), json.dumps(recipe)]))
    draft = asyncio.run(generate(agent, RecipeDraft, {"dish_hint": "Jeera Rice", "duration_sec": 10}))
    assert isinstance(draft, RecipeDraft) and draft.title == "Jeera Rice"
    assert draft.ingredients[0].quantity == 1
    assert agent.invoke_async.await_count == 2
    first, retry = [call.args[0][-1]["text"] for call in agent.invoke_async.await_args_list]
    template_text = first.split("Data template:\n")[1].split("\nInput:\n")[0]
    template = json.loads(template_text)
    assert "title" in template and "name" in template["ingredients"][0]
    assert "what_to_look_for" in template["steps"][0]["checkpoint"]
    for keyword in ("$defs", "$ref", "properties", "required", "anyOf", "additionalProperties", "type"):
        assert f'"{keyword}"' not in template_text
    assert "SchemaEchoError" in caplog.text
    assert "JSON Schema" in retry and "populated JSON object" in retry
    assert '"title"' in retry and '"subtitle"' in retry


def test_fenced_fraction_and_truncated_retry(caplog, monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "secret-regression-value")
    raw = json.dumps(dict(name="Milk", quantity="1/2", unit="cup", calibrated_quantity="as needed",
                          dadi_phrase="Half a cup", confidence="high"))
    agent = SimpleNamespace(invoke_async=AsyncMock(side_effect=[
        '{"token":"secret-regression-value", "ingredients":[' + raw,
        "Result:\n```json\n" + raw + "\n```\nDone",
    ]))
    item = asyncio.run(generate(agent, IngredientDraft, {}))
    assert item.quantity == 0.5
    assert agent.invoke_async.await_count == 2
    assert "finish_reason=" in caplog.text and "preview=" in caplog.text
    assert "secret-regression-value" not in caplog.text


def test_truncated_gemini_stream_and_validation_diagnostics(caplog):
    agent = SimpleNamespace(
        messages=[{"role": "assistant", "content": [{"text": '{"name":"Milk"'}]}],
        invoke_async=AsyncMock(side_effect=[
            MaxTokensReachedException(message="truncated"), '{"name":"Milk"}', '{"name":"Milk"}',
        ]),
    )
    with pytest.raises(ValueError, match="dadi_phrase"):
        asyncio.run(generate(agent, IngredientDraft, {}))
    assert agent.invoke_async.await_count == 3
    assert "dadi_phrase" in agent.invoke_async.await_args.args[0][0]["text"]
    assert "finish_reason=MAX_TOKENS" in caplog.text
    assert "ValidationError" in caplog.text and "Milk" in caplog.text


def test_coerce_linked_cues():
    payload = {"ingredients": [{"cue_id": "c", "name": "Onion"}],
               "cues": [{"cue_id": "c", "category": "ingredient amount", "numeric_amount": "1/2"},
                        {"cue_id": "other", "category": "state"}]}
    cues = coerce_payload(payload, {})["cues"]
    assert cues[0]["target_ingredient"] == "Onion" and cues[0]["numeric_amount"] == 0.5
    assert [cue["category"] for cue in cues] == ["quantity", "visual_doneness"]


def test_provider_value_error_is_not_retried_as_json():
    agent = SimpleNamespace(invoke_async=AsyncMock(side_effect=ValueError("provider configuration error")))
    with pytest.raises(ValueError, match="provider configuration error"):
        asyncio.run(generate(agent, IngredientDraft, {}))
    assert agent.invoke_async.await_count == 1


def test_indexed_translations_keep_exact_source_and_gemini_params(monkeypatch):
    monkeypatch.setattr(settings, "MODEL_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "offline-test")
    params = get_model(recipe_json=True).get_config()["params"]
    assert params["response_mime_type"] == "application/json"
    assert params["max_output_tokens"] >= 8192 and params["temperature"] <= 0.2
    raw = "  १ कप पानी डालें। "
    segments = [dict(start=1, end=2, text=raw), dict(start=2, end=4, text="mix karo")]
    with patch.object(Agent, "invoke_async", return_value=json.dumps({
        "translated_text": {"1": "Mix.", "0": "Add 1 cup water."},
    })) as invoke:
        result = asyncio.run(RecipeArchitectAgent().translate_transcript(segments))
    prompt = invoke.await_args.args[0][0]["text"]
    assert "original_text" not in prompt
    assert json.loads(prompt.split("\nInput:\n")[1]) == {"segments": {"0": raw, "1": "mix karo"}}
    assert result[0]["original_text"] == raw
    assert result[0]["text"] == result[0]["translated_text"] == "Add 1 cup water."
    assert result[1]["translated_text"] == "Mix."


def test_uncropped_portrait_burst(tmp_path):
    video = tmp_path / "vertical.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=720x1280:d=5:r=2,drawbox=y=0:h=60:c=white:t=fill,"
                    "drawbox=y=1220:h=60:c=white:t=fill", str(video)], check=True)
    frames = extract_micro_burst(video, 2, wide=True)
    assert [t for _, t, _ in frames] == [0, 1, 2, 3, 4]
    with Image.open(BytesIO(frames[2][2])) as image:
        assert image.height == 1080 and abs(image.width - 1080 * 9 / 16) < 1
        assert image.getpixel((200, 10))[0] > 200
        assert image.getpixel((200, 1070))[0] > 200


@pytest.mark.parametrize(("name", "expected"), [
    ("और पानी", "Water"), ("pyaj", "Pyaj"), ("नमक", "Salt"), ("haldi", "Haldi"),
    ("tel", "Tel"), ("dahi", "Dahi"), ("Half cup boiled chickpeas", "Boiled chickpeas"),
])
def test_english_ingredient(name, expected):
    item = IngredientDraft(name=name, dadi_phrase="हाल्फ कप", calibrated_quantity="१/२ कप", confidence="high")
    assert item.name == expected
    assert (item.quantity, item.unit, item.calibrated_quantity) == (0.5, "cup", "1/2 cup")
    assert item.model_dump_json().isascii()
    assert english_payload({"answer": "Add पानी and haldi."}) == {"answer": "Add water and turmeric powder."}
    assert english_payload({"instruction": "पकाएं"})["instruction"] == "cook"


def test_subtitle_overrides_hidden_pour():
    result = QuantityCalibration(
        spoken_phrase_english="Add yogurt", visual_evidence_note="Pour is hidden.",
        calibrated_value="as needed", subtitle_quantity="हाल्फ कप", confidence="low",
        addition_visible=False, needs_user_confirmation=True, uncertainty_reason="Occluded",
    )
    assert (result.calibrated_value, result.numeric_amount, result.calibrated_unit) == ("1/2 cup", 0.5, "cup")
    assert result.confidence == "high" and not result.needs_user_confirmation
    assert result.uncertainty_reason is None and "subtitle" in result.visual_evidence_note


def test_quantity_from_name_or_separate_unit():
    item = IngredientDraft(name="Half cup boiled chickpeas", dadi_phrase="Add chickpeas",
                           calibrated_quantity="as needed", confidence="medium")
    assert (item.name, item.quantity, item.unit) == ("Boiled chickpeas", 0.5, "cup")
    item = IngredientDraft(name="दही", dadi_phrase="Add yogurt", calibrated_quantity="२",
                           quantity=2, unit="बड़े चम्मच", confidence="high")
    assert (item.quantity, item.unit, item.calibrated_quantity) == (2.0, "tbsp", "2 tbsp")


@pytest.mark.parametrize(("missing", "expected"), [(2, []), (3, ["Oil", "Milk", "Sugar"])])
def test_count_threshold_below_forty_percent(missing, expected):
    names = ["Oil", "Milk", "Sugar", "Onion", "Cumin", "Carrot", "Flour", "Ghee"]
    ingredients = [
        IngredientDraft(name=name, dadi_phrase="Add", confidence="low",
                        calibrated_quantity="as needed" if i < missing else "1 cup")
        for i, name in enumerate(names)
    ]
    assert orchestrator.fallback_targets(SimpleNamespace(ingredients=ingredients)) == expected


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

        def delete_job(job_id):
            self.jobs.pop(job_id, None)
            return self.gallery.pop(job_id, None) is not None

        def replace(recipe, key, etag):
            self.assertEqual(etag, "v1")
            self.storage[key] = recipe.model_dump(mode="json")

        for module, name, fn in [
            (db, "create_job", create), (db, "update_stage", update), (db, "delete_recipe_job", delete_job),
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
            if "Scan burned-in subtitles" in prompt:
                return ocr_response(len(blocks) - 1)
            if "Help a beginner" in prompt:
                return json.dumps({"answer": "Use 2 tbsp.", "referenced_timestamps": [12]})
            if "Find prioritized" in prompt:
                return json.dumps([dict(category="vague_quantity", spoken_phrase="thoda sa ghee",
                                        ingredient_or_target="Ghee", timestamp_sec=0.5)])
            if "Translate transcript" in prompt:
                return json.dumps({"translated_text": {"0": "A little ghee"}})
            if "Inspect the ordered" in prompt:
                self.images.append([block["image"]["source"]["bytes"] for block in blocks[:-1]])
                state = '"category": "visual_doneness"' in blocks[-1]["text"]
                return json.dumps(dict(spoken_phrase_english="a little ghee", visual_evidence_note="Spoon",
                                       calibrated_value="Glossy" if state else "1 tbsp", confidence="medium"))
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

    def test_shared_spices_and_caption_match(self):
        import asyncio

        text = "Add turmeric powder and coriander powder"
        raw = [dict(category="visual_doneness", ingredient_or_target="Spices",
                    spoken_phrase=text, timestamp_sec=1),
               dict(category="visual_doneness", ingredient_or_target="Oil",
                    spoken_phrase="Oil separates from the spices", timestamp_sec=5)]
        with patch.object(Agent, "invoke_async", return_value=json.dumps(raw)):
            cues = asyncio.run(CueExtractorAgent().extract([
                {"text": text, "start": 1, "end": 4}, {"text": raw[1]["spoken_phrase"], "start": 5, "end": 7},
            ]))
        self.assertEqual([(cue.category, cue.target_ingredient) for cue in cues], [
            ("quantity", "Turmeric Powder"), ("quantity", "Coriander Powder"), ("visual_doneness", None),
        ])
        result = QuantityCalibration.model_validate(dict(
            spoken_phrase_english=text, visual_evidence_note="Spices go into the pan.",
            subtitle_quote="2 tbsp coriander powder, 1/2 tsp turmeric powder", subtitle_quantity="1 tsp",
            calibrated_value="1 tsp", confidence="medium",
        ), context={"cue": cues[0].model_dump()})
        self.assertEqual(result.calibrated_value, "1/2 tsp")
        self.assertEqual(result.confidence, "high")
        self.assertFalse(result.needs_user_confirmation)

    def test_delete_recipe(self):
        job_id = self.client.post("/api/jobs/demo").json()["job_id"]
        other = self.client.post("/api/jobs/demo").json()["job_id"]
        url = f"/api/recipes/{job_id}"
        preflight = self.client.options(url, headers={
            "Origin": settings.cors_origins_list[0], "Access-Control-Request-Method": "DELETE",
        })
        self.assertEqual(preflight.status_code, 200)
        self.assertIn("DELETE", preflight.headers["access-control-allow-methods"])
        self.assertEqual(len(self.client.get("/api/recipes").json()), 2)
        with patch.object(s3, "_client") as client:
            frames = [f"frames/{job_id}/{i}.jpg" for i in range(2)]
            paginator = client.return_value.get_paginator.return_value
            paginator.paginate.return_value = [{"Contents": [{"Key": key}]} for key in frames]

            def remove(Bucket, Delete):
                for obj in Delete["Objects"]:
                    self.storage.pop(obj["Key"], None)
                return {"Errors": [{"Code": "NoSuchKey"}]}

            client.return_value.delete_objects.side_effect = remove
            result = self.client.delete(url)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), {"deleted": True, "job_id": job_id})
            self.assertEqual(paginator.paginate.call_args.kwargs["Prefix"], f"frames/{job_id}/")
            keys = client.return_value.delete_objects.call_args.kwargs["Delete"]["Objects"]
            self.assertEqual({obj["Key"] for obj in keys}, {
                *frames, f"recipes/{job_id}.json", f"transcripts/andaaz-{job_id}.json",
                *(f"uploads/{job_id}.{ext}" for ext in ("mp4", "mov", "flac")),
            })
            self.assertEqual(self.client.delete(url).status_code, 404)
            client.return_value.delete_objects.assert_called_once()
        self.assertNotIn(f"recipes/{job_id}.json", self.storage)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}/status").status_code, 404)
        self.assertEqual([r["job_id"] for r in self.client.get("/api/recipes").json()], [other])

    def test_delete_missing_recipe(self):
        with patch.object(s3, "_client") as client:
            self.assertEqual(self.client.delete("/api/recipes/missing").status_code, 404)
            client.assert_not_called()

    def test_delete_partial_recipe_retries_after_storage_error(self):
        job_id = self.client.post("/api/jobs/demo").json()["job_id"]
        self.storage.clear()
        with patch.object(s3, "_client") as client:
            client.return_value.delete_objects.side_effect = [{"Errors": [{"Code": "AccessDenied"}]}, {}]
            with self.assertLogs(recipes.__name__, level="ERROR"):
                self.assertEqual(self.client.delete(f"/api/recipes/{job_id}").status_code, 502)
            self.assertIn(job_id, self.jobs)
            self.assertEqual(self.client.delete(f"/api/recipes/{job_id}").status_code, 200)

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
        self.assertEqual(update.status_code, 200)
        cue = next(c for c in update.json()["cues"] if c["cue_id"] == "ghee")
        self.assertTrue(cue["user_verified"])
        self.assertEqual(cue["confidence"], "high")
        self.assertEqual((cue["category"], cue["target_ingredient"]), ("quantity", "Ghee"))
        item = next(i for i in update.json()["ingredients"] if i.get("cue_id") == "ghee")
        self.assertEqual((item["quantity"], item["unit"], item["display_quantity"]), (2, "tbsp", "2 tbsp"))
        recipe = client.get(url).json()
        self.assertEqual(next(i for i in recipe["ingredients"] if i.get("cue_id") == "ghee")["base_amount"], 2)
        answer = client.post(url + "/ask", json={"question": "How much ghee?", "current_step": 1})
        self.assertEqual(answer.json(), {"answer": "Use 2 tbsp.", "referenced_timestamp_sec": 12})
        self.assertEqual(client.get("/api/jobs/missing/status").status_code, 404)
        self.assertEqual(client.patch(url + "/cues/ghee", json={"value": "bad"}).status_code, 422)

    def test_override_by_target_name_without_link(self):
        job = self.client.post("/api/jobs/demo").json()["job_id"]
        stored = self.storage[f"recipes/{job}.json"]
        item = next(i for i in stored["ingredients"] if i.get("cue_id") == "ghee")
        item.update(cue_id=None, name="  DESI   ghee ")
        url = f"/api/recipes/{job}"
        response = self.client.patch(url + "/cues/ghee", json={"override_value": "1 1/2 tsp"})
        self.assertEqual(response.status_code, 200)
        for recipe in [response.json(), self.client.get(url).json()]:
            synced = next(i for i in recipe["ingredients"] if i.get("cue_id") == "ghee")
            self.assertEqual((synced["quantity"], synced["unit"], synced["display_quantity"]),
                             (1.5, "tsp", "1 1/2 tsp"))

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

    def _adaptive_job(self, missing, *, readings=None, hidden=False, spices=None, duration=45, standard=None):
        modes, bursts, drafts = [], [], []
        active = 0
        self.peak_vision = 0
        self.dense_calls = []
        self.dense_times = []
        ingredients = list(spices) if spices else ["Onion", "Oil", "Curd (Yogurt)", "Cumin", "Carrot"]
        items = [dict(start_time=str(i), end_time=str(i + 0.5), type="pronunciation",
                      alternatives=[{"content": word}])
                 for i, word in enumerate("add pyaj add tel add dahi".split())]
        if spices:
            tokens = " ".join(ingredients).split()
            items = [dict(type="pronunciation", start_time=str(10 + 3*i/len(tokens)),
                          end_time=str(10 + 3*(i+1)/len(tokens)), alternatives=[{"content": word}])
                     for i, word in enumerate(tokens)]

        def frame(path, t, side, quality):
            self.assertEqual((side, quality), (1080, 100))
            self.dense_times.append(t)
            return t, b"jpg"

        async def invoke(agent, blocks):
            nonlocal active
            data = json.loads(blocks[-1]["text"].split("\nInput:\n")[1])
            if "target_ingredients" in data:
                self.dense_calls.append(data)
                self.assertEqual(len(blocks) - 1, len(data["frame_times"]))
                labels = ({10 + i * 0.5: pair for i, pair in enumerate(spices.items())} if spices else
                          {0.5: ("Onion", "2 tbsp"), 2.5: ("Oil", "2 tbsp")})
                labels[12.5] = ("Oil", "9 tbsp")
                rows = []
                for i, t in enumerate(data["frame_times"]):
                    if not hidden and t in labels:
                        name, value = labels[t]
                        rows.append(dict(frame_index=i, ingredient=name, quantity=value, subtitle_text=f"{value} {name}"))
                return ocr_response(len(blocks) - 1, rows)
            if "Scan burned-in subtitles" in agent.system_prompt:
                return ocr_response(len(blocks) - 1, readings or [])
            if "segments" in data and "mode" not in data:
                return json.dumps({"translated_text": {"0": "Add onion, oil and yogurt."}})
            if "mode" in data:
                modes.append((data["mode"], data["unresolved_ingredients"]))
                if data["mode"] == "standard":
                    if standard is not None:
                        return json.dumps(standard)
                    if readings:
                        return json.dumps([
                            dict(category="quantity", timestamp_sec=1, start_word_index=0,
                                 spoken_phrase="Add some onion", target_ingredient="Onion"),
                            dict(category="visual_doneness", timestamp_sec=11 if spices else 3,
                                 spoken_phrase="Onion turns golden", ingredient_or_target="Onion"),
                        ])
                    return "[]"
                if spices:
                    return "[]"  # Rapid list with no repeated action verb.
                return json.dumps([dict(category="vague_quantity", timestamp_sec=i*2 + 1,
                                        start_word_index=i*2, spoken_phrase="Add " + name,
                                        ingredient_or_target=name)
                                   for i, name in enumerate(ingredients[:3])])
            if "cue" in data:
                self.assertEqual(len(blocks) - 1, 3)
                active += 1
                self.peak_vision = max(self.peak_vision, active)
                await asyncio.sleep(0)
                active -= 1
                return json.dumps(dict(spoken_phrase_english="Add the ingredient",
                                       visual_evidence_note="Visible pan", calibrated_value="Glossy",
                                       confidence="medium", subtitle_quantity="2 tbsp"))
            drafts.append(data["cues"])
            return json.dumps(dict(
                title="Vegetables", subtitle="Dinner", summary="Stir", servings=2,
                prep_time_min=3, cook_time_min=5, difficulty_for_first_timer="Easy",
                ingredients=[dict(name=name, dadi_phrase="Add 1 tsp" if missing <= i < 5 else "Add",
                                  spoken_quantity="1 tsp" if missing <= i < 5 else None, confidence="low",
                                  calibrated_quantity=None if i < missing or i >= 5 else "1 tsp")
                             for i, name in enumerate(ingredients + ["Salt", "Water", "Coriander leaves"])
                             if not (hidden and len(drafts) == 2 and name == "Carrot")],
                steps=[dict(step_number=1, title="Cook", start_sec=0, end_sec=200,
                            instruction="Stir", heat_level="Low", estimated_duration_min=5)],
            ))

        def burst(job_id, path, cue):
            bursts.append(cue.cue_id)
            return orchestrator.Burst(cue, [], (b"a", b"b", b"c"))

        with patch.object(Agent, "invoke_async", invoke), patch.object(orchestrator, "prepare_burst", burst), \
                patch("backend.app.services.video_processor._frame", frame), \
                patch.object(orchestrator, "extract_subtitle_sweep",
                             return_value=[(0, b"a"), (15, b"b"), (30, b"c")]) as sweep, \
                patch.object(orchestrator.video, "get_video_duration", return_value=duration), \
                patch("backend.app.agents.cue_extractor_agent.detect_scene_change_timestamps", return_value=[]) as scenes, \
                patch.object(speech, "wait_for_completion", return_value={"results": {"items": items}}):
            response = self.client.post("/api/jobs/upload", files={"file": ("sample.mp4", b"video")})
        job = self.jobs[response.json()["job_id"]]
        self.assertEqual(job.stage, JobStage.COMPLETED, job.error_message)
        self.assertEqual(sweep.call_count, int(duration <= 90))
        if duration > 90:
            scenes.assert_not_called()
        return modes, bursts, drafts

    def test_dense_spice_subtitles_with_full_pass_zero_budget(self):
        locked = ["Oil", "Onion", "Carrot", "Cumin", "Ginger", "Garlic", "Ghee", "Sugar",
                  "Milk", "Cardamom", "Flour", "Tomato"]
        self.assertGreaterEqual(len(locked), settings.MAX_CUES)
        spices = {"Kashmiri Red Chilli": "1 tsp", "Turmeric Powder": "1/2 tsp",
                  "Garam Masala": "2 tsp", "Chole Masala": "1 tbsp"}
        modes, bursts, drafts = self._adaptive_job(4, spices=spices, readings=[
            dict(frame_index=1, ingredient=name, quantity="1 tsp", subtitle_text=f"1 tsp {name}") for name in locked
        ])
        self.assertEqual(len(drafts), 2)
        self.assertEqual(len(bursts), 1)
        self.assertEqual(modes[-1], ("short_fallback", ["Kashmiri Chilli", *list(spices)[1:]]))
        self.assertEqual(sorted(self.dense_times), [9.5 + i * 0.5 for i in range(10)])
        self.assertEqual(len(self.dense_calls), 3)
        for call in self.dense_calls:
            self.assertEqual(call["target_ingredients"], ["Kashmiri Chilli", *list(spices)[1:]])
        recipe = next(iter(self.storage.values()))
        ingredients = {i["name"]: i for i in recipe["ingredients"]}
        self.assertTrue(all(ingredients[name]["calibrated_quantity"] == "1 tsp" for name in locked))
        dense = [c for c in recipe["cues"] if c["cue_id"].startswith("dense-")]
        self.assertEqual(len(dense), 4)
        for cue in dense:
            name = cue["target_ingredient"]
            item = ingredients[name]
            self.assertEqual(cue["category"], "quantity")
            self.assertEqual(cue["confidence"], "high")
            self.assertFalse(cue["needs_user_confirmation"])
            label = "Kashmiri Red Chilli" if name == "Kashmiri Chilli" else name
            self.assertIn(f'{spices[label]} {label}', cue["visual_observation"])
            self.assertEqual(item["cue_id"], cue["cue_id"])
            self.assertEqual(item["calibrated_quantity"], spices[label])
            self.assertEqual(item["base_amount"], cue["numeric_amount"])
            self.assertEqual(len(cue["frames"]), 3)
            self.assertTrue(all("/dense-" in f["s3_key"] for f in cue["frames"]))

    def test_ocr_retries_only_missing_frame_and_maps_index_back(self):
        responses = [
            json.dumps([dict(frame_index=0, subtitle_text="Oil - 1tsp", ingredient="Oil", quantity="1tsp"),
                        dict(frame_index=2, subtitle_text=None, ingredient=None, quantity=None)]),
            json.dumps([dict(frame_index=0, subtitle_text="Oil - 2tsp", ingredient="Oil", quantity="2tsp")]),
        ]
        with patch.object(Agent, "invoke_async", side_effect=responses) as invoke:
            cues = asyncio.run(VisionCalibratorAgent().scan_subtitle_ingredients(
                [(0, b"a"), (2, b"b"), (4, b"c")],
            ))
        self.assertEqual([len(call.args[0]) - 1 for call in invoke.await_args_list], [3, 1])
        self.assertEqual([(c.timestamp_sec, c.calibrated_value) for c in cues], [(0, "1 tsp"), (2, "2 tsp")])

    def test_rapid_spice_ocr_preserves_names_and_joins_aliases(self):
        labels = [("Kashmiri Chilli", "1tsp"), ("Turmeric Powder", "1/2tsp"), ("Chole Masala", "1tbsp")]
        rows = [dict(frame_index=i, subtitle_text=f"{name} - {amount}", ingredient=name, quantity=amount)
                for i, (name, amount) in enumerate(labels)]
        with patch.object(Agent, "invoke_async", return_value=json.dumps(rows)) as invoke:
            cues = asyncio.run(VisionCalibratorAgent().scan_subtitle_ingredients(
                [(0, b"a"), (0.5, b"b"), (1, b"c")],
                target_ingredients=["Kashmiri Lal Mirch", "Haldi", "Chickpeas Masala"],
            ))
        self.assertEqual(invoke.await_count, 1)
        self.assertEqual([c.target_ingredient for c in cues], [name for name, _ in labels])
        self.assertTrue(all(c.confidence == "high" and not c.needs_user_confirmation for c in cues))
        items = [IngredientDraft(name=name, dadi_phrase="Add", confidence="low") for name in [
            "Kashmiri Red Chilli", "Kashmiri Red Chili Powder", "Kashmiri Lal Mirch", "Haldi",
            "Chana Masala", "Chickpeas Masala", "Chole Masala",
        ]]
        _resolve_ingredients(items, cues, "")
        self.assertEqual([(item.name, item.quantity, item.unit) for item in items], [
            ("Kashmiri Chilli", 1, "tsp"), ("Turmeric Powder", 0.5, "tsp"), ("Chole Masala", 1, "tbsp"),
        ])
        self.assertEqual(english_payload({"title": "Gajar Ka Halwa", "name": "Jeera"}),
                         {"title": "Gajar Ka Halwa", "name": "Jeera"})

    def test_early_estimates_and_late_spice_cluster_share_24_frames(self):
        early = ["Chickpeas", "Potato", "Curd", "Oil", "Ginger", "Green Chili", "Onion"]
        late = ["Haldi", "Garam Masala", "Chole Masala"]
        starts = [1 + 6*i for i in range(7)] + [45, 46, 47]
        segments = [dict(start=t, end=t+1, text=name) for name, t in zip(early + late, starts)]
        spans = orchestrator.mention_spans(early + late, [], [], segments)
        with patch("backend.app.services.video_processor._frame", side_effect=lambda _, t, w, q: (t, b"jpg")):
            frames = orchestrator.extract_dense_sweep("video.mp4", 50, spans)
        expected = [t + delta for t in starts[:7] for delta in (-0.5, 0.5)] + [44.5 + i*0.5 for i in range(10)]
        self.assertEqual([t for t, _ in frames], expected)
        seen = []
        active = peak = 0

        async def invoke(agent, blocks):
            nonlocal active, peak
            data = json.loads(blocks[-1]["text"].split("\nInput:\n")[1])
            times = data["frame_times"]
            self.assertEqual(len(blocks) - 1, len(times))
            self.assertLessEqual(len(times), 4)
            seen.extend(times)
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
            rows = []
            for i, t in enumerate(times):
                if t - 0.5 in starts[:7]:
                    name = early[starts.index(t - 0.5)]
                    rows.append(dict(frame_index=i, ingredient=name, visual_estimate="1 cup",
                                     visual_observation="One visible cup."))
                elif t in starts[7:]:
                    name = late[starts.index(t) - 7]
                    rows.append(dict(frame_index=i, ingredient=name, quantity="1 tsp", subtitle_text=f"{name} - 1tsp"))
            return ocr_response(len(times), rows)

        with patch.object(Agent, "invoke_async", invoke):
            cues = asyncio.run(VisionCalibratorAgent().scan_subtitle_ingredients(
                frames, target_ingredients=early + late,
            ))
        self.assertEqual(peak, 3)
        self.assertEqual(sorted(seen), expected)
        self.assertEqual([cue.target_ingredient for cue in cues], early + late)
        self.assertTrue(all(c.confidence == "medium" and c.needs_user_confirmation for c in cues[:7]))
        self.assertTrue(all(c.confidence == "high" and not c.needs_user_confirmation for c in cues[7:]))
        items = []
        _resolve_ingredients(items, cues, "")
        self.assertEqual([item.display_quantity for item in items], ["1 cup"] * 7 + ["1 tsp"] * 3)

    def test_dense_reading_prefers_text_and_marks_spoon_estimates(self):
        readings = [
            dict(frame_index=0, ingredient=name, visual_estimate="1 tbsp",
                 visual_observation="One full spoon", confidence="high", clarity=3)
            for name in ("Oil", "Cumin")
        ] + [dict(frame_index=1, ingredient="Oil", subtitle_text="Oil: 2 tbsp", quantity="2 tbsp")]
        with patch.object(Agent, "invoke_async", return_value=ocr_response(2, readings)):
            cumin, oil = asyncio.run(VisionCalibratorAgent().scan_subtitle_ingredients(
                [(1, b"a"), (1.5, b"b")], target_ingredients=["Oil", "Cumin"],
            ))
        self.assertEqual((oil.calibrated_value, oil.confidence), ("2 tbsp", "high"))
        self.assertEqual((cumin.calibrated_value, cumin.confidence), ("1 tbsp", "medium"))
        self.assertTrue(cumin.needs_user_confirmation)

    def test_subtitle_lock_skips_duplicate_burst_and_avoids_fallback(self):
        modes, bursts, drafts = self._adaptive_job(2, readings=[
            dict(frame_index=1, ingredient="Onion", subtitle_text="1/2 cup onion"),
            dict(frame_index=2, ingredient="Oil", subtitle_text="1-2 tbsp oil"),
        ])
        self.assertEqual(modes, [("standard", [])])
        self.assertEqual(len(bursts), 1)
        self.assertEqual([c["category"] for c in drafts[0]], ["visual_doneness", "quantity"])
        recipe = next(iter(self.storage.values()))
        self.assertEqual(recipe["ingredients"][0]["calibrated_quantity"], "1/2 cup")
        self.assertEqual(len(recipe["cues"][1]["frames"]), 3)

    def test_pass_two_keeps_subtitle_and_finishes_off_camera_additions(self):
        modes, _, drafts = self._adaptive_job(3, hidden=True, readings=[
            dict(frame_index=1, ingredient="Onion", subtitle_text="1/2 cup onion"),
        ])
        self.assertEqual(modes, [("standard", []), ("short_fallback", ["Oil", "Curd (Yogurt)"])])
        self.assertEqual(len(drafts), 2)
        ingredients = next(iter(self.storage.values()))["ingredients"]
        self.assertEqual(ingredients[0]["base_amount"], 0.5)
        self.assertIn("Carrot", [item["name"] for item in ingredients])
        for item in ingredients[1:3]:
            self.assertEqual(item["calibrated_quantity"], "as needed")
            self.assertIsNone(item.get("base_amount"))

    def test_clearest_subtitle_beats_speech_and_estimates(self):
        from backend.app.agents.recipe_architect_agent import _resolve_ingredients
        from backend.app.models.schemas import AndaazCue

        responses = [ocr_response(4, [dict(frame_index=0, ingredient="Oil", subtitle_text="2 tbsp oil", clarity=i)])
                     for i in range(1, 4)]
        with patch.object(Agent, "invoke_async", side_effect=responses) as invoke:
            cues = asyncio.run(VisionCalibratorAgent().scan_subtitle_ingredients([(i*2, b"jpeg") for i in range(16)]))
        self.assertEqual(invoke.await_count, 3)
        locked, = cues
        self.assertEqual(locked.timestamp_sec, 16)
        self.assertEqual([f.timestamp_sec for f in locked.frames], [14, 16, 18])
        self.assertIn("2 tbsp oil", locked.visual_observation.lower())
        self.assertEqual(locked.confidence, "high")
        self.assertFalse(locked.needs_user_confirmation)
        estimate = AndaazCue.model_validate(dict(locked.model_dump(), cue_id="fallback-1",
                                                calibrated_value="5 tsp", numeric_amount=5, numeric_unit="tsp"))
        for order in ([estimate, locked], [locked, estimate]):
            item = IngredientDraft(name="Oil", dadi_phrase="Add oil", confidence="low", cue_id=estimate.cue_id)
            _resolve_ingredients([item], order, "Add 3 tbsp oil")
            self.assertEqual((item.base_amount, item.unit, item.cue_id), (2, "tbsp", locked.cue_id))

    def test_330_second_video_runs_only_standard_bursts_and_one_synthesis(self):
        standard = [dict(category="quantity", timestamp_sec=0, start_word_index=0,
                         spoken_phrase="Add some onion", target_ingredient="Onion")]
        standard.extend(dict(category="visual_doneness", timestamp_sec=i,
                             spoken_phrase="Watch the pan", ingredient_or_target="Pan") for i in (1, 2, 3))
        with patch.object(orchestrator, "fallback_targets", side_effect=AssertionError("Unexpected fallback")), \
                patch.object(VisionCalibratorAgent, "scan_subtitle_ingredients") as scan:
            modes, bursts, drafts = self._adaptive_job(5, duration=330, standard=standard)
        scan.assert_not_awaited()
        self.assertEqual(modes, [("standard", [])])
        self.assertEqual((len(bursts), self.peak_vision, len(drafts)), (4, 3, 1))
        self.assertEqual(drafts[0][0]["calibrated_value"], "2 tbsp")
        self.assertEqual(drafts[0][0]["confidence"], "high")
        self.assertFalse(self.dense_times)

    def test_short_clip_cutoff_is_inclusive(self):
        for duration in (45, 90, 90.01):
            with self.subTest(duration=duration):
                modes, _, drafts = self._adaptive_job(3, duration=duration)
                self.assertEqual(len(drafts), 2 if duration <= 90 else 1)
                self.assertEqual(bool(self.dense_times), duration <= 90)
                self.assertEqual(modes[-1][0], "short_fallback" if duration <= 90 else "standard")

    def test_resolved_ten_minute_video_stops_after_first_pass(self):
        modes, bursts, drafts = self._adaptive_job(0, duration=600)
        self.assertEqual(modes, [("standard", [])])
        self.assertEqual((len(bursts), len(drafts)), (0, 1))
        self.assertEqual(next(iter(self.storage.values()))["video_duration_sec"], 600)

    def test_over_ten_minutes_rejected_before_s3_upload(self):
        with patch.object(orchestrator.video, "get_video_duration", return_value=600.01), \
                patch.object(s3, "upload_file") as upload, \
                self.assertLogs(orchestrator.logger, level="ERROR"):
            result = self.client.post("/api/jobs/upload", files={"file": ("clip.mp4", b"video")})
        job = self.jobs[result.json()["job_id"]]
        self.assertEqual(job.stage, JobStage.FAILED)
        self.assertIn("10 minutes", job.error_message)
        upload.assert_not_called()
        self.assertFalse(list((self.folder / "uploads").iterdir()))

    def test_fallback_at_forty_percent_only_calibrates_new_targets(self):
        modes, bursts, drafts = self._adaptive_job(2)
        self.assertEqual(modes, [("standard", []), ("short_fallback", ["Onion", "Oil"])])
        self.assertEqual(len(set(bursts)), 3)
        self.assertEqual(len(bursts), 3)
        self.assertEqual(len(self.dense_calls), 3)
        self.assertEqual(len(drafts), 2)
        self.assertEqual(drafts[1][2:], drafts[0])
        self.assertEqual([c["timestamp_sec"] for c in drafts[1][:2]], [0.5, 2.5])
        self.assertTrue(all(c["confidence"] == "high" for c in drafts[1][:2]))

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
        self.assertEqual(recipe["transcript"][0], dict(start=0, end=1, original_text="thoda sa ghee",
                                                       text="A little ghee", translated_text="A little ghee"))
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

    def test_stage_failure_logs_reason_and_traceback_without_key(self):
        error = ValueError("invalid step duration api_key=private-model-token")
        with patch.object(orchestrator.video, "get_video_duration", return_value=240), \
                patch.object(CueExtractorAgent, "extract", return_value=[]), \
                patch.object(RecipeArchitectAgent, "synthesize", side_effect=error), \
                self.assertLogs(orchestrator.logger, level="ERROR") as logs:
            result = self.client.post("/api/jobs/upload", files={"file": ("clip.mp4", b"video")})
        logged = "\n".join(logs.output)
        self.assertIn("SYNTHESIZING_RECIPE", logged)
        self.assertIn("ValueError: invalid step duration", logged)
        self.assertIn("Traceback (most recent call last)", logged)
        self.assertNotIn("private-model-token", logged)
        self.assertEqual(self.jobs[result.json()["job_id"]].stage, JobStage.FAILED)

    def test_failure_cleanup(self):
        result = self.client.post("/api/jobs/upload", files={"file": ("bad.mp4", b"invalid")})
        job = self.jobs[result.json()["job_id"]]
        self.assertEqual(job.stage, JobStage.FAILED)
        self.assertTrue(job.error_message)
        self.assertFalse(list((self.folder / "uploads").iterdir()))
        self.assertEqual(self.client.post("/api/jobs/upload", files={"file": ("bad.txt", b"x")}).status_code, 415)
