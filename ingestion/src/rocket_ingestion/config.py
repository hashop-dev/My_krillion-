"""Environment-driven configuration for Rocket data collection pipelines."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestionSettings(BaseSettings):
    """Configuration loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ingestion_output_dir: Path = Field(default=Path("staging/raw"))
    ingestion_log_level: str = Field(default="INFO")

    wikidata_user_agent: str = Field(
        default="RocketIngestion/0.1.0 (https://github.com/rocket-trivia/rocket; mailto:ingestion@example.com)"
    )
    wikidata_endpoint_url: str = Field(default="https://query.wikidata.org/sparql")
    wikidata_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    wikidata_max_retries: int = Field(default=4, ge=0, le=10)
    wikidata_rate_limit_seconds: float = Field(default=1.0, ge=0.0, le=60.0)
    wikidata_batch_size: int = Field(default=25, ge=1, le=500)
    wikidata_max_records: int = Field(default=100, ge=1, le=100_000)

    wordnet_local_path: Path | None = Field(default=None)
    importer_database_url: str | None = Field(default=None)

    @field_validator("wikidata_user_agent")
    @classmethod
    def validate_user_agent(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 10 or "python-httpx" in stripped.lower():
            raise ValueError(
                "wikidata_user_agent must be a descriptive Wikimedia-compliant User-Agent"
            )
        return stripped
