from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings

load_dotenv()


class Settings(BaseSettings):
    AWS_REGION: str = "ap-southeast-2"
    BEDROCK_REGION: str = "us-east-1"
    S3_BUCKET_NAME: str = "andaaz-se-media-sn24-2026"
    DDB_TABLE_NAME: str = "AndaazSeJobs"
    MODEL_PROVIDER: Literal["bedrock", "gemini"] = "bedrock"
    GEMINI_API_KEY: str = Field(default="", repr=False)
    GEMINI_MODEL_ID: str = "gemini-2.5-flash"
    BEDROCK_MODEL_ID: str = "amazon.nova-pro-v1:0"
    BEDROCK_FALLBACK_MODEL_ID: str = "amazon.nova-lite-v1:0"
    MAX_VIDEO_DURATION_SEC: int = Field(default=600, gt=0)
    MAX_CUES: int = Field(default=12, ge=1, le=12)
    FRAME_MAX_WIDTH: int = Field(default=960, gt=0)
    FRAME_JPEG_QUALITY: int = Field(default=85, ge=1, le=100)
    CORS_ORIGINS: str = "http://localhost:3000"
    TMP_MEDIA_DIR: str = "./tmp_media"

    @property
    def cors_origins_list(self) -> list[str]:
        return [value.strip() for value in self.CORS_ORIGINS.split(",") if value.strip()]


settings = Settings()
