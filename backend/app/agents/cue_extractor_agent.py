from pathlib import Path

from ..config import settings
from ..models.schemas import CandidateCue, CueCategory
from ..services.transcribe_service import TranscriptSegment
from ..services.video_service import detect_scene_change_timestamps
from .bedrock_client import Agent, get_model
from .structured import generate


class CueExtractorAgent:
    async def extract(
        self, segments: list[TranscriptSegment], dish_hint: str | None = None,
        max_cues: int = settings.MAX_CUES,
    ) -> list[CandidateCue]:
        limit = min(settings.MAX_CUES, max_cues)
        if not segments or limit <= 0:
            return []
        agent = Agent(
            model=get_model(), callback_handler=None,
            system_prompt=(
                "Find prioritized Hindi, English and Hinglish cooking cues requiring vision. "
                "Quote spoken_phrase verbatim, isolate vague_term and ingredient_or_target. "
                "Consider thoda sa, andaaze se, chutki, handful, heaped spoon, jab tak rang "
                "badal jaye, ghee chhod de, and gestures like aise milao. Use seconds within "
                "the spoken segment. Keep initial_estimate null unless supported. No invented "
                "speech. Return an empty list if nothing needs vision."
            ),
        )
        raw = await generate(agent, list[CandidateCue], {
            "dish_hint": dish_hint, "segments": segments, "max_cues": limit,
        })
        cues: list[CandidateCue] = []
        seen = set()
        for cue in raw:
            key = (cue.timestamp_sec, cue.category, cue.ingredient_or_target.casefold())
            if key in seen or not any(s["start"] <= cue.timestamp_sec <= s["end"] for s in segments):
                continue
            seen.add(key)
            cue.cue_id = f"cue-{len(cues) + 1}"
            cues.append(cue)
            if len(cues) == limit:
                break
        return cues


def supplement_scenes(
    cues: list[CandidateCue], path: Path, duration: float, max_cues: int = settings.MAX_CUES,
) -> list[CandidateCue]:
    limit = min(max_cues, settings.MAX_CUES)
    result = [cue for cue in cues if cue.timestamp_sec <= duration][:limit]
    if len(result) < min(3, limit):
        scenes = detect_scene_change_timestamps(path, max_scenes=3)
        # Continuous shots may have no cuts. Sample their interiors as a last resort.
        for t in [*scenes, *(duration * i / 4 for i in range(1, 4))]:
            if len(result) >= min(3, limit):
                break
            if not 0 <= t < duration or any(abs(t - c.timestamp_sec) < min(1, duration / 8) for c in result):
                continue
            result.append(CandidateCue(
                cue_id=f"scene-{len(result) + 1}", timestamp_sec=t, spoken_phrase="",
                category=CueCategory.VISUAL_DONENESS, ingredient_or_target="Pan contents",
            ))
    return sorted(result, key=lambda cue: cue.timestamp_sec)
