import json
import re
from typing import Any

from strands import Agent, tool
from strands.models import BedrockModel
from strands.models.gemini import GeminiModel

from ..config import settings

__all__ = ["Agent", "tool", "get_model", "get_bedrock_model", "jpeg_block", "extract_json_payload"]


def get_bedrock_model(*, fallback: bool = False, recipe_json: bool = False) -> BedrockModel | GeminiModel:
    """Keep the existing factory entry point for agents using either provider."""
    if settings.MODEL_PROVIDER == "gemini":
        if not settings.GEMINI_API_KEY.strip():
            raise ValueError("Set GEMINI_API_KEY in backend/.env when MODEL_PROVIDER=gemini")
        return GeminiModel(
            client_args={"api_key": settings.GEMINI_API_KEY},
            model_id=settings.GEMINI_MODEL_ID,
            params={
                "response_mime_type": "application/json",
                "max_output_tokens": 16384,
                "temperature": 0.1,
            } if recipe_json else {},
        )

    model_id = settings.BEDROCK_FALLBACK_MODEL_ID if fallback else settings.BEDROCK_MODEL_ID
    return BedrockModel(model_id=model_id, region_name=settings.BEDROCK_REGION, streaming=False)


get_model = get_bedrock_model


def jpeg_block(jpeg_bytes: bytes) -> dict[str, Any]:
    return {"image": {"format": "jpeg", "source": {"bytes": jpeg_bytes}}}


def extract_json_payload(raw_text: str) -> dict[str, Any] | list[Any]:
    """Read one outer JSON value. Never salvage nested fragments of a truncated reply."""
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw_text, re.I | re.S)
    text = fence[1] if fence else raw_text
    start = re.search(r"[\[{]", text)
    if not start:
        raise ValueError("Expected a JSON object or array in the model response.")
    payload, _ = json.JSONDecoder().raw_decode(text, start.start())
    return payload
