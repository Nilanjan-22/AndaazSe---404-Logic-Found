import re
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from ..config import settings
from ..models.schemas import CandidateCue, CueCategory
from ..services.transcribe_service import TranscriptSegment
from ..services.video_service import detect_scene_change_timestamps
from .bedrock_client import Agent, get_model
from .english import ENGLISH, split_ingredient
from .measurements import ingredient_key, spoken_measurement
from .structured import generate


_PREVIEW = re.compile(
    r"\b(?:ingredients? list|shopping list|we(?:'ll| will)? need|you(?:'ll| will)? need|"
    r"recap|we used|humne liya|humein? chahiye|samagri)\b|सामग्री|हमें चाहिए", re.I,
)
_ACTION = re.compile(
    r"\b(?:add(?:ing)?|pour(?:ing)?|mix(?:ing)?|stir|sprinkle|fold|toss|daal\w*|dalenge|"
    r"milao|milaye\w*|bhun\w*|fry)\b|डाल|मिला|भून", re.I,
)
_VAGUE = re.compile(
    r"\b(?:little|some|pinch|handful|splash|dash|drizzle|by eye|to taste|as needed|"
    r"roughly|bit|spoonful|thod\w*|chutki|andaa?ze|mutthi|itna)\b|थोड़|चुटकी|अंदाज|मुट्ठी", re.I,
)


_SPICE = re.compile(
    r"\b(?:turmeric(?: powder)?|coriander powder|ground coriander|red chill?i powder|"
    r"cumin(?: powder)?|black pepper|paprika|cardamom|cinnamon|garam masala)\b", re.I,
)


class LocatedCue(CandidateCue):
    start_word_index: int | None = Field(default=None, ge=0, description="Zero-based first word of the action")


def _separate_targets(cues: list[LocatedCue]) -> list[CandidateCue]:
    result = []
    for cue in cues:
        spices = _SPICE.findall(cue.spoken_phrase) if _ACTION.search(cue.spoken_phrase) else []
        if cue.category == CueCategory.QUANTITY or (
            _ACTION.search(cue.spoken_phrase) and (_VAGUE.search(cue.spoken_phrase) or len(spices) > 1)
        ):
            names = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s*&\s*", cue.target_ingredient or cue.ingredient_or_target,
                             flags=re.I)
            if len(spices) > 1 and (len(names) > 1 or names[0].casefold() in {"spices", "spice mix"}):
                names = spices
            for name in names:
                if name.strip():
                    target, _ = split_ingredient(name)
                    result.append(cue.model_copy(update={
                        "category": CueCategory.QUANTITY, "target_ingredient": target,
                        "ingredient_or_target": target,
                    }))
        else:
            result.append(cue)
    return result


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w\u0900-\u097f]+", text.casefold().replace("।", " "))


def _word_index(items: list[dict[str, Any]]) -> list[tuple[str, float]]:
    words = []
    for item in items:
        if "start_time" in item and item.get("alternatives"):
            content = item["alternatives"][0].get("content", "")
            words.extend((token, float(item["start_time"])) for token in _tokens(content))
    return words


def _anchor(cue: CandidateCue, words: list[tuple[str, float]], segments: list[TranscriptSegment]) -> float | None:
    """Resolve repeated quotes by proximity to the model's proposed time."""
    if isinstance(cue, LocatedCue) and cue.start_word_index is not None and cue.start_word_index < len(words):
        return words[cue.start_word_index][1]
    phrase = _tokens(cue.spoken_phrase)
    if not phrase:
        return None
    starts = [
        t for i, (word, t) in enumerate(words)
        if word == phrase[0] and [w for w, _ in words[i:i + len(phrase)]] == phrase
    ]
    if not starts:
        # Legacy transcripts have only segment times. Never guess a word's duration.
        starts = [s["start"] for s in segments
                  if " ".join(phrase) in " ".join(_tokens(s["text"]))]
    if starts:
        return min(starts, key=lambda t: abs(t - cue.timestamp_sec))
    # Translated quotes cannot always be matched literally.
    segment = next((s for s in segments if s["start"] <= cue.timestamp_sec <= s["end"]), None)
    if not segment:
        return None
    target = ingredient_key(cue.ingredient_or_target)
    matches = [t for w, t in words if segment["start"] <= t <= segment["end"] and ingredient_key(w) == target]
    return min(matches, key=lambda t: abs(t - cue.timestamp_sec), default=segment["start"])


def _spread(cues: list[CandidateCue], limit: int) -> list[CandidateCue]:
    """Keep the last doneness checkpoint, then fill gaps across the timeline."""
    if len(cues) <= limit:
        return sorted(cues, key=lambda c: c.timestamp_sec)
    last = max((c for c in cues if c.category == CueCategory.VISUAL_DONENESS),
               key=lambda c: c.timestamp_sec, default=cues[0])
    chosen = [last]
    while len(chosen) < limit:
        chosen.append(max(
            (cue for cue in cues if cue not in chosen),
            key=lambda cue: min(abs(cue.timestamp_sec - c.timestamp_sec) for c in chosen),
        ))
    return sorted(chosen, key=lambda c: c.timestamp_sec)


class CueExtractorAgent:
    async def extract(
        self, segments: list[TranscriptSegment], dish_hint: str | None = None,
        max_cues: int = settings.MAX_CUES,
        *, word_items: list[dict[str, Any]] | None = None,
        mode: Literal["standard", "short_fallback"] = "standard",
        unresolved_ingredients: list[str] | None = None,
        locked_ingredients: set[str] | None = None,
    ) -> list[CandidateCue]:
        limit = min(settings.MAX_CUES, max_cues)
        targets = {ingredient_key(n): n for n in unresolved_ingredients or []}
        locked = {ingredient_key(n) for n in locked_ingredients or ()}
        fallback = mode == "short_fallback"
        if not segments or limit <= 0 or (fallback and not targets):
            return []
        words = _word_index(word_items or [])
        instructions = (
            "Find only active additions of the listed unresolved ingredients, using their exact "
            "English names. Return only quantity. Include ordinary unmeasured additions. "
            "Look for daalenge, daal do, add kar rahe hain, mix kar or pours. "
            if fallback else
            "Only select explicit quantity phrases (thoda sa, ek chutki, andaze se, handful) "
            "and key visual_doneness changes (jab tak rang badal jaye, ghee chhod de). "
            "Include shared additions listing multiple unmeasured spices as separate quantity cues. "
            "Exclude other ordinary unmeasured additions and technique gestures. "
        )
        agent = Agent(
            model=get_model(), callback_handler=None,
            system_prompt=(
                "Find prioritized Hindi, English and Hinglish cooking cues requiring vision. "
                "Read the entire timeline first, including the finish. Ignore ingredient previews, "
                "shopping lists, introductions and recaps. Only select active cooking. "
                "Skip quantity cues measured anywhere in speech (2 tbsp, 1 cup, 1 tsp, 200g, "
                "spoken numbers or counts) or in locked_ingredients. Keep all doneness changes "
                "even for locked ingredients. One quantity per ingredient at its primary addition, most "
                "representative first. Use one consistent ingredient_or_target name per ingredient. "
                "For every measurement use category quantity and an explicit English target_ingredient. "
                "Split a shared addition of spices into separate quantity records even in one sentence, "
                "one per spice, each at its own word index. Never group spices as one target. "
                "Use visual_doneness only for state changes such as oil separating from spices, "
                "with null target_ingredient. Never classify measurements as doneness. "
                "Translate spoken_phrase and vague_term to concise English. Set start_word_index "
                "to the first word of the addition in indexed_words and timestamp_sec to its start. "
                "Cover early, middle and late stages. Never invent speech. Return [] if none. "
                + instructions + ENGLISH
            ),
        )
        raw = await generate(agent, list[LocatedCue], {
            "dish_hint": dish_hint, "segments": segments, "candidate_limit": limit * 3,
            "mode": mode, "unresolved_ingredients": list(targets.values()),
            "locked_ingredients": sorted(locked),
            "indexed_words": [(i, word) for i, (word, _) in enumerate(words)],
        })
        transcript = " ".join(s["text"] for s in segments)
        cues: list[CandidateCue] = []
        seen = set()
        # Prefer an explicit action over a bare voiceover fragment for the same ingredient.
        for cue in sorted(_separate_targets(raw), key=lambda c: not _ACTION.search(c.spoken_phrase)):
            if _PREVIEW.search(cue.spoken_phrase):
                continue
            if cue.category == CueCategory.QUANTITY:
                if not cue.ingredient_or_target:
                    continue
                target = ingredient_key(cue.ingredient_or_target)
                if target in locked or (fallback and target not in targets) or spoken_measurement(transcript, target):
                    continue
                start = _anchor(cue, words, segments)
                if start is None:
                    continue
                segment = next((s for s in segments if s["start"] <= start <= s["end"]), None)
                if not segment or (_PREVIEW.search(segment["text"]) and not _ACTION.search(segment["text"])):
                    continue
                if not fallback and not _VAGUE.search(f"{cue.vague_term} {cue.spoken_phrase}"):
                    if (len(_SPICE.findall(cue.spoken_phrase)) < 2
                            and len(_SPICE.findall(segment["text"])) < 2):
                        continue
                if fallback and not _ACTION.search(segment["text"]):
                    continue
                cue.timestamp_sec = start
                key = (cue.category, target)
            elif not fallback and cue.category == CueCategory.VISUAL_DONENESS:
                key = (cue.category, cue.ingredient_or_target.casefold(), cue.timestamp_sec)
            else:
                continue
            if key in seen or not any(s["start"] <= cue.timestamp_sec <= s["end"] for s in segments):
                continue
            seen.add(key)
            cues.append(cue)
        cues = _spread(cues, limit)
        for index, cue in enumerate(cues, 1):
            cue.cue_id = f"cue-{index}"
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
