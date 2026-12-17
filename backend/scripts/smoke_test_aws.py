"""Run with python backend/scripts/smoke_test_aws.py from the repository root."""

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.bedrock_client import Agent, get_bedrock_model
from app.config import settings
from app.services.s3_service import check_bucket


def check_binary(name: str) -> str:
    executable = shutil.which(name)
    if not executable:
        raise FileNotFoundError(f"Install FFmpeg and add {name} to PATH")
    result = subprocess.run([executable, "-version"], capture_output=True, check=True, timeout=10)
    return result.stdout.decode(errors="replace").splitlines()[0]


def check_identity() -> str:
    sts = boto3.client("sts", region_name=settings.AWS_REGION)
    return sts.get_caller_identity()["Arn"]


def check_table() -> str:
    db = boto3.client("dynamodb", region_name=settings.AWS_REGION)
    return db.describe_table(TableName=settings.DDB_TABLE_NAME)["Table"]["TableStatus"]


def check_transcribe() -> str:
    client = boto3.client("transcribe", region_name=settings.AWS_REGION)
    client.list_transcription_jobs(MaxResults=1)
    return "ListTranscriptionJobs succeeded"


def check_model() -> str:
    agent = Agent(model=get_bedrock_model(), callback_handler=None)
    reply = str(agent("Reply with only OK.")).strip()
    if not reply:
        raise RuntimeError("Empty model reply")
    return reply


def main() -> int:
    region = settings.AWS_REGION
    model = (
        settings.GEMINI_MODEL_ID
        if settings.MODEL_PROVIDER == "gemini"
        else f"{settings.BEDROCK_MODEL_ID} ({settings.BEDROCK_REGION})"
    )
    checks: list[tuple[str, Callable[[], object]]] = [
        ("ffmpeg", lambda: check_binary("ffmpeg")),
        ("ffprobe", lambda: check_binary("ffprobe")),
        ("STS", check_identity),
        (f"S3 {settings.S3_BUCKET_NAME} ({region})", check_bucket),
        (f"DynamoDB {settings.DDB_TABLE_NAME} ({region})", check_table),
        (f"Transcribe ({region})", check_transcribe),
        (f"Strands {settings.MODEL_PROVIDER} {model}", check_model),
    ]
    failed = False
    for name, check in checks:
        try:
            print(f"[PASS] {name}: {check()}", flush=True)
        except Exception as exc:
            failed = True
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}", flush=True)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
