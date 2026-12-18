import unittest
from unittest.mock import patch

from pydantic import ValidationError

from backend.app.agents import cue_extractor_agent as extractor
from backend.app.agents.measurements import spoken_measurement
from backend.app.agents.recipe_architect_agent import IngredientDraft, _resolve_ingredients
from backend.app.agents.vision_calibrator_agent import QuantityCalibration
from backend.app.models.schemas import AndaazCue, CandidateCue
from backend.app.services.transcribe_service import parse_transcript_segments


def candidate(target, phrase, timestamp, category="vague_quantity"):
    return CandidateCue(ingredient_or_target=target, spoken_phrase=phrase,
                        timestamp_sec=timestamp, category=category)


class CookingCuesTest(unittest.IsolatedAsyncioTestCase):
    async def extract(self, segments, candidates, **kwargs):
        with patch.object(extractor, "Agent"), patch.object(extractor, "get_model"), \
                patch.object(extractor, "generate", return_value=candidates):
            return await extractor.CueExtractorAgent().extract(segments, **kwargs)

    async def test_reel_word_alignment_and_measured_neighbor(self):
        items = [
            {"start_time": str(i / 4), "end_time": str((i + 1) / 4),
             "alternatives": [{"content": word}], "type": "pronunciation"}
            for i, word in enumerate("ab 2 tbsp oil daalo phir pyaaz daalenge aur mix karo".split())
        ]
        segments, _ = parse_transcript_segments({"results": {"items": items}})
        cues = await self.extract(segments, [
            candidate("Oil", "oil daalo", 1.2),
            candidate("Onion", "pyaaz daalenge", 2.7),
        ], word_items=items, mode="short_fallback", unresolved_ingredients=["Oil", "Onion"])
        self.assertEqual([(c.ingredient_or_target, c.timestamp_sec) for c in cues], [("Onion", 1.5)])

    async def test_long_video_primary_addition_and_final_checkpoint(self):
        phrases = [
            (0, "we need milk and ghee"), (20, "thoda sa ghee daal do"),
            (25, "ab ghee mix kar"), (35, "add carrots"), (130, "cheeni daalenge"),
            (275, "jab tak ghee chhod de"), (290, "recap we used milk"),
        ]
        segments = [dict(start=t, end=t + 3, text=text) for t, text in phrases]
        raw = [candidate(name, text, t + 2) for name, (t, text) in zip(
            ["milk", "ghee", "desi ghee", "carrots", "sugar"], phrases)]
        raw.extend([candidate("pan", phrases[5][1], 275, "visual_doneness"),
                    candidate("milk", phrases[6][1], 290)])
        cues = await self.extract(segments, raw)
        self.assertEqual([c.timestamp_sec for c in cues], [20, 275])
        fallback = await self.extract(segments, raw, mode="short_fallback",
                                      unresolved_ingredients=["Carrots", "Sugar", "Milk"])
        self.assertEqual([c.timestamp_sec for c in fallback], [35, 130])
        limited = await self.extract(segments, raw, max_cues=1)
        self.assertEqual([c.timestamp_sec for c in limited], [275])

    def test_visual_estimates_require_confirmation(self):
        fields = dict(spoken_phrase_english="add sugar", confidence="high",
                      visual_evidence_note="A visible pile", calibrated_value="½ cup")
        result = QuantityCalibration(**fields)
        self.assertEqual((result.numeric_amount, result.calibrated_unit), (0.5, "cup"))
        self.assertEqual(result.confidence, "medium")
        self.assertTrue(result.needs_user_confirmation)
        fields["calibrated_value"] = "as needed"
        with self.assertRaises(ValidationError):
            QuantityCalibration(**fields)
        self.assertEqual(QuantityCalibration(**fields, addition_visible=False).confidence, "low")
        self.assertEqual(QuantityCalibration(**fields, genuinely_to_taste=True).calibrated_value, "to taste")

    def test_spoken_quantity_wins_and_missing_links_recover(self):
        self.assertIsNone(spoken_measurement("add onions 1 cup milk", "onion"))
        self.assertEqual(spoken_measurement("milk 1 cup daalenge", "milk"), "1 cup")
        transcript = "Add 200g carrots, 1 cup milk, 1 tsp jeera and 2 tbsp ghee. Cheeni daalo."
        for name, expected in [("carrot", "200g"), ("milk", "1 cup"), ("cumin", "1 tsp"), ("ghee", "2 tbsp")]:
            self.assertEqual(spoken_measurement(transcript, name), expected)
        cues = [AndaazCue(
            cue_id=name, category="vague_quantity", timestamp_sec=5, spoken_phrase_original=name,
            spoken_phrase_english=name, vague_term="", ingredient_or_target=name,
            visual_observation="spoon", calibrated_value="1 tsp", numeric_amount=1,
            numeric_unit="tsp", confidence="medium",
        ) for name in ["ghee", "cheeni", "elaichi"]]
        items = [IngredientDraft(name=name, dadi_phrase=name, calibrated_quantity="as needed",
                                 confidence="low") for name in ["Ghee", "Sugar"]]
        _resolve_ingredients(items, cues, transcript)
        self.assertEqual((items[0].calibrated_quantity, items[0].cue_id), ("2 tbsp", None))
        self.assertEqual((items[1].calibrated_quantity, items[1].cue_id), ("1 tsp", "cheeni"))
        self.assertEqual((items[2].name, items[2].base_amount), ("Elaichi", 1))
