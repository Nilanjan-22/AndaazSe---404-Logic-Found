import json
import re
from typing import Any

from strands import Agent, tool
from strands.models import BedrockModel

from ..config import settings

__all__ = ["Agent", "tool", "get_bedrock_model", "jpeg_block", "extract_json_payload"]


def get_bedrock_model(*, fallback: bool = False) -> BedrockModel:
    model_id = settings.BEDROCK_FALLBACK_MODEL_ID if fallback else settings.BEDROCK_MODEL_ID
    return BedrockModel(model_id=model_id, region_name=settings.BEDROCK_REGION, streaming=False)


def jpeg_block(jpeg_bytes: bytes) -> dict[str, Any]:
    return {"image": {"format": "jpeg", "source": {"bytes": jpeg_bytes}}}


def extract_json_payload(raw_text: str) -> dict[str, Any] | list[Any]:
    """Prefer fenced JSON, then look for an object or array in surrounding prose."""
    decoder = json.JSONDecoder()
    fences = re.findall(r"```(?:json)?\s*(.*?)```", raw_text, re.I | re.S)
    for text in [*fences, raw_text]:
        for start in re.finditer(r"[\[{]", text):
            try:
                payload, _ = decoder.raw_decode(text, start.start())
            except json.JSONDecodeError:
                continue
            return payload
    raise ValueError("Expected a JSON object or array in the model response.")
