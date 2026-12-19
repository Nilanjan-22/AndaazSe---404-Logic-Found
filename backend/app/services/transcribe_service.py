import time
from functools import lru_cache
from typing import Any

import boto3

from ..config import settings
from ..models.schemas import TranscriptSegment
from .s3_service import download_json


@lru_cache
def _client() -> Any:
    return boto3.client("transcribe", region_name=settings.AWS_REGION)


def start_job(job_id: str, media_s3_uri: str) -> str:
    job_name = f"andaaz-{job_id}"
    _client().start_transcription_job(
        TranscriptionJobName=job_name,
        Media={"MediaFileUri": media_s3_uri},
        IdentifyMultipleLanguages=True,
        LanguageOptions=["hi-IN", "en-IN"],
        OutputBucketName=settings.S3_BUCKET_NAME,
        OutputKey=f"transcripts/{job_name}.json",
    )
    return job_name


def wait_for_completion(
    job_name: str, poll_sec: float = 5, timeout_sec: float = 600
) -> dict[str, Any]:
    """Poll a job created by start_job and return its S3 transcript."""
    if poll_sec <= 0:
        raise ValueError("poll_sec must be positive")
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        job = _client().get_transcription_job(TranscriptionJobName=job_name)["TranscriptionJob"]
        status = job["TranscriptionJobStatus"]
        if status == "COMPLETED":
            return download_json(f"transcripts/{job_name}.json")
        if status == "FAILED":
            raise RuntimeError(f"{job_name} failed: {job.get('FailureReason', 'unknown reason')}")
        time.sleep(max(0, min(poll_sec, deadline - time.monotonic())))
    raise TimeoutError(f"{job_name} did not complete within {timeout_sec}s")


def source_segments(
    transcript_json: dict[str, Any], grouped: list[TranscriptSegment],
) -> list[TranscriptSegment]:
    """Preserve Transcribe segment strings, including their punctuation and spacing."""
    rows = transcript_json.get("results", transcript_json).get("audio_segments") or []
    if not rows or not all(row.get("transcript") and "start_time" in row and "end_time" in row for row in rows):
        return grouped
    if len(grouped) > len(rows) and any(float(r["end_time"]) - float(r["start_time"]) > 15 for r in rows):
        return grouped
    return [
        TranscriptSegment(start=float(row["start_time"]), end=float(row["end_time"]), text=row["transcript"])
        for row in rows
    ]


def parse_transcript_segments(
    transcript_json: dict[str, Any],
) -> tuple[list[TranscriptSegment], list[str]]:
    """Split at sentence endings, one-second pauses, or ten-second windows."""
    results = transcript_json.get("results", transcript_json)
    languages: list[str] = []
    segments: list[TranscriptSegment] = []

    def remember(code: str | None) -> None:
        if code and code not in languages:
            languages.append(code)

    remember(results.get("language_code"))
    for entry in results.get("language_identification", []):
        remember(entry.get("code") or entry.get("language_code"))
    for entry in results.get("language_codes", []):
        remember(entry.get("language_code") if isinstance(entry, dict) else entry)

    new_sentence = True
    for item in results.get("items", []):
        remember(item.get("language_code"))
        alternatives = item.get("alternatives") or []
        if not alternatives:
            continue
        word = alternatives[0].get("content", "").strip()
        if not word:
            continue
        if item.get("type") == "punctuation":
            if segments:
                segments[-1]["text"] += word
                new_sentence |= word.endswith((".", "!", "?", "।", "॥", "…"))
            continue
        if "start_time" not in item or "end_time" not in item:
            continue
        start, end = float(item["start_time"]), float(item["end_time"])
        if (new_sentence or start - segments[-1]["end"] >= 1
                or end - segments[-1]["start"] > 10):
            segments.append({"start": start, "end": end, "text": word})
            new_sentence = False
        else:
            segments[-1]["text"] += " " + word
            segments[-1]["end"] = end
    return segments, languages
