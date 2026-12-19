import asyncio
import json

from pydantic import BaseModel, Field, FiniteFloat

from ..models.schemas import AskResponse, RecipeArtifact
from ..services.transcribe_service import TranscriptSegment
from .bedrock_client import Agent, get_model, tool
from .english import ENGLISH
from .structured import generate


class AnswerDraft(BaseModel):
    answer: str = Field(min_length=1)
    referenced_timestamp_sec: FiniteFloat | None = None
    referenced_timestamps: list[FiniteFloat] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    return f"{total // 60:02d}:{total % 60:02d}"


def _resolve_timestamp(
    citations: list[float | None], times: set[float], fallback: float,
) -> float:
    valid = [t for t in citations if t is not None]
    for t in valid:
        if t in times:
            return t
    if times:
        for t in valid:
            nearest = min(times, key=lambda x: abs(x - t))
            if abs(nearest - t) <= 3.0:
                return nearest
    return fallback


class CookAlongAgent:
    def ask_sync(
        self, recipe: RecipeArtifact, question: str, current_step: int,
        segments: list[TranscriptSegment], timeout_sec: float,
    ) -> AskResponse:
        """Run Strands on a worker loop and cancel cooperative provider calls on timeout."""
        return asyncio.run(asyncio.wait_for(
            self.ask(recipe, question, current_step, segments), timeout=timeout_sec,
        ))

    async def ask(
        self, recipe: RecipeArtifact, question: str, current_step: int,
        segments: list[TranscriptSegment] | None = None,
    ) -> AskResponse:
        steps = {s.step_number: s for s in recipe.steps}
        if current_step not in steps:
            raise ValueError("Unknown recipe step")
        cues = [c.model_dump(mode="json", exclude={"frames"}) for c in recipe.cues]
        transcript = segments or []
        formatted_transcript = [
            {
                "mmss": _fmt_mmss(float(s.get("start", 0.0))),
                "start": s.get("start", 0.0),
                "text": s.get("text", ""),
            }
            for s in transcript
            if s.get("text")
        ]

        @tool
        def get_step_details(step_number: int) -> str:
            """Get a numbered recipe step with sensory cues and warnings."""
            step = steps.get(step_number)
            return step.model_dump_json(exclude={"checkpoint": {"frame_presigned_url"}}) if step else "No such step"

        @tool
        def search_transcript_and_cues(query: str) -> str:
            """Find relevant lines in the transcript and decoded cues."""
            tokens = [w for w in query.casefold().split() if len(w) > 2]
            rows = [*formatted_transcript, *cues]
            hits = [
                r for r in rows
                if query.casefold() in str(r).casefold()
                or (tokens and any(tok in str(r).casefold() for tok in tokens))
            ]
            return json.dumps(hits[:12], ensure_ascii=False)

        agent = Agent(
            model=get_model(), tools=[get_step_details, search_transcript_and_cues],
            callback_handler=None,
            system_prompt=(
                "Help a beginner with the current recipe. Always check the supplied transcript "
                "first—the cook often mentions substitutions, tips, and warnings verbally even "
                "if they are not in the step summary. Start the answer with what the cook/recipe "
                "says and its video timestamp formatted strictly as MM:SS (note: values like 8.23 "
                "are seconds, i.e., 00:08—never write 08:23; prefer the provided mmss field). "
                "Prefer confirmed user_override_value over estimates. Set referenced_timestamp_sec "
                "to the exact numeric start seconds of the matching transcript line, cue, or step. "
                "Only say the video does not cover a substitution or fix if it is genuinely absent "
                "from BOTH the recipe AND the entire transcript; in that case, start a new line "
                "with 'General guidance:' and give one concise, practical Indian cooking tip "
                "without attaching a timestamp to it. Say when unsure." + ENGLISH
            ),
        )
        result = await generate(agent, AnswerDraft, {
            "question": question,
            "current_step": current_step,
            "recipe": recipe.model_dump(mode="json", exclude={
                "cues": True, "video_presigned_url": True, "transcript": True,
                "steps": {"__all__": {"checkpoint": {"frame_presigned_url"}}},
            }),
            "cues": cues,
            "transcript": formatted_transcript,
        })
        times = {s.start_sec for s in recipe.steps} | {s.end_sec for s in recipe.steps}
        times.update(s.checkpoint.timestamp_sec for s in recipe.steps if s.checkpoint)
        times.update(c.timestamp_sec for c in recipe.cues)
        times.update(float(s["start"]) for s in transcript if "start" in s)
        citations = [result.referenced_timestamp_sec, *result.referenced_timestamps]
        timestamp = _resolve_timestamp(citations, times, steps[current_step].start_sec)
        return AskResponse(answer=result.answer, referenced_timestamp_sec=timestamp)