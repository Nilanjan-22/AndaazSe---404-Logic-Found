from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

from ..config import settings
from ..models.schemas import JobStage, JobStatusResponse, RecipeArtifact, RecipeSummary, StageLog


def _table() -> Any:
    return boto3.resource("dynamodb", region_name=settings.AWS_REGION).Table(settings.DDB_TABLE_NAME)


def _decimalize(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: _decimalize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_decimalize(item) for item in value]
    return value


def _log(stage: JobStage, message: str, duration_ms: int | None) -> StageLog:
    return StageLog(
        stage=stage, message=message, timestamp_iso=datetime.now(UTC).isoformat(),
        duration_ms=duration_ms,
    )


def create_job(job_id: str, title: str) -> JobStatusResponse:
    status = JobStatusResponse(
        job_id=job_id, title=title, stage=JobStage.QUEUED, progress_percent=0,
        logs=[_log(JobStage.QUEUED, "Job queued", 0)],
    )
    _table().put_item(Item=status.model_dump(mode="json"), ConditionExpression="attribute_not_exists(job_id)")
    return status


def update_stage(
    job_id: str, stage: JobStage, progress_percent: int, message: str,
    duration_ms: int | None = None, error_message: str | None = None,
) -> JobStatusResponse:
    if not 0 <= progress_percent <= 100:
        raise ValueError("progress_percent must be between 0 and 100")
    log = _log(stage, message, duration_ms)
    response = _table().update_item(
        Key={"job_id": job_id},
        ConditionExpression="attribute_exists(job_id)",
        UpdateExpression=(
            "SET #stage = :stage, progress_percent = :progress, error_message = :error, "
            "#logs = list_append(if_not_exists(#logs, :empty), :entry)"
        ),
        ExpressionAttributeNames={"#stage": "stage", "#logs": "logs"},
        ExpressionAttributeValues={
            ":stage": log.stage.value, ":progress": progress_percent,
            ":error": error_message or (message if log.stage == JobStage.FAILED else None),
            ":empty": [], ":entry": [log.model_dump(mode="json")],
        },
        ReturnValues="ALL_NEW",
    )
    return JobStatusResponse.model_validate(response["Attributes"])


def get_job(job_id: str) -> dict[str, Any] | None:
    return _table().get_item(Key={"job_id": job_id}, ConsistentRead=True).get("Item")


def get_job_status(job_id: str) -> JobStatusResponse | None:
    item = get_job(job_id)
    return JobStatusResponse.model_validate(item) if item else None


def delete_recipe_job(job_id: str) -> bool:
    try:
        _table().delete_item(Key={"job_id": job_id}, ConditionExpression=Attr("recipe_ready").eq(True))
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def save_recipe_pointer(recipe: RecipeArtifact | RecipeSummary, recipe_s3_key: str) -> None:
    summary = RecipeSummary.model_validate(recipe, from_attributes=True)
    _table().update_item(
        Key={"job_id": summary.job_id},
        ConditionExpression="attribute_exists(job_id)",
        UpdateExpression="SET recipe_s3_key = :key, recipe_summary = :summary, recipe_ready = :ready",
        ExpressionAttributeValues={
            ":key": recipe_s3_key, ":summary": _decimalize(summary.model_dump(mode="json")),
            ":ready": True,
        },
    )


def _scan(**kwargs: Any) -> Iterator[dict[str, Any]]:
    table = _table()
    while True:
        page = table.scan(**kwargs)
        yield from page["Items"]
        if not page.get("LastEvaluatedKey"):
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def list_jobs() -> list[JobStatusResponse]:
    return [JobStatusResponse.model_validate(item) for item in _scan()]


def list_recipes() -> list[RecipeSummary]:
    items = _scan(FilterExpression=Attr("recipe_ready").eq(True), ProjectionExpression="recipe_summary",
                  ConsistentRead=True)
    summaries = [RecipeSummary.model_validate(item["recipe_summary"]) for item in items]
    return sorted(summaries, key=lambda recipe: recipe.created_at_iso, reverse=True)
