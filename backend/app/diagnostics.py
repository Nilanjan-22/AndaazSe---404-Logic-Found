"""Bounded model diagnostics and credential-safe exception logging."""
import logging
import re
import traceback

from .config import settings


def redact(text: str) -> str:
    if settings.GEMINI_API_KEY:
        text = text.replace(settings.GEMINI_API_KEY, "[REDACTED]")
    text = re.sub(r"AIza[\w-]{30,}", "[REDACTED]", text)
    return re.sub(
        r"""(?i)((?:api[_-]?key|x-goog-api-key|authorization|access_token|[?&]key|"""
        r"""aws_secret_access_key|x-amz-signature|x-amz-security-token)['"]?\s*[:=]\s*['"]?(?:bearer\s+)?)[^'"\s&,}]+""",
        r"\1[REDACTED]", text,
    )


def preview(text: str, limit: int = 350) -> str:
    return " ".join(redact(text).split())[:limit]


def log_failure(logger: logging.Logger, job_id: str, stage: str, exc: Exception) -> None:
    # Redact the complete chain before logging. A default exc_info would append it unredacted.
    trace = redact("".join(traceback.format_exception(exc)))
    logger.exception(
        "Job %s stage=%s %s: %s\n%s", job_id, stage, type(exc).__name__,
        preview(str(exc)), trace, exc_info=False,
    )
