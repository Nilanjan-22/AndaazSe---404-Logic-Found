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

        @tool
        def get_step_details(step_number: int) -> str:
            """Get a numbered recipe step with sensory cues and warnings."""
            step = steps.get(step_number)
            return step.model_dump_json(exclude={"checkpoint": {"frame_presigned_url"}}) if step else "No such step"

        @tool
        def search_transcript_and_cues(query: str) -> str:
            """Find literal phrases or ingredients in the transcript and decoded cues."""
            rows = [*transcript, *cues]
            return json.dumps([r for r in rows if query.casefold() in str(r).casefold()][:10],
                              ensure_ascii=False)

        agent = Agent(
            model=get_model(), tools=[get_step_details, search_transcript_and_cues],
            callback_handler=None,
            system_prompt=(
                "Help a beginner with the current recipe. Start the answer with what the recipe "
                "specifies and its video timestamp (MM:SS). Ground this opening in the supplied "
                "recipe or recipe tools. Prefer confirmed user_override_value over estimates. "
                "Set referenced_timestamp_sec to the same source timestamp in seconds. Use the "
                "current step start if no more relevant timestamp fits. "
                "If the user asks for a substitution or fix the video does not cover, explicitly "
                "say it isn't in the original recipe. Then start a new line with 'General guidance' "
                "and give one concise, practical Indian cooking tip. Never attribute that tip "
                "to the video or attach a timestamp to it. Say when unsure." + ENGLISH
            ),
        )
        result = await generate(agent, AnswerDraft, {
            "question": question, "current_step": current_step,
            "recipe": recipe.model_dump(mode="json", exclude={
                "cues": True, "video_presigned_url": True, "transcript": True,
                "steps": {"__all__": {"checkpoint": {"frame_presigned_url"}}},
            }),
            "cues": cues,
        })
        times = {s.start_sec for s in recipe.steps} | {s.end_sec for s in recipe.steps}
        times.update(s.checkpoint.timestamp_sec for s in recipe.steps if s.checkpoint)
        times.update(c.timestamp_sec for c in recipe.cues)
        times.update(s["start"] for s in transcript)
        citations = [result.referenced_timestamp_sec, *result.referenced_timestamps]
        timestamp = next((t for t in citations if t in times), steps[current_step].start_sec)
        return AskResponse(answer=result.answer, referenced_timestamp_sec=timestamp)
