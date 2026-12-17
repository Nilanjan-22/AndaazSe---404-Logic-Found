from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import jobs, recipes

app = FastAPI(title="Andaaz Se")
app.include_router(jobs.router)
app.include_router(recipes.router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "aws_region": settings.AWS_REGION,
        "bedrock_region": settings.BEDROCK_REGION,
        "s3_bucket": settings.S3_BUCKET_NAME,
        "ddb_table": settings.DDB_TABLE_NAME,
        "bedrock_model": settings.BEDROCK_MODEL_ID,
    }
