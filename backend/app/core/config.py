import warnings
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    EmailStr,
    PostgresDsn,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Use top level .env file (one level above ./backend/)
        env_file="../.env",
        env_ignore_empty=True,
        extra="ignore",
    )
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 8
    FRONTEND_HOST: str = "http://localhost:5173"
    FASTAPI_ENV: Literal["development"] | None = None

    PROJECT_NAME: str
    DATABASE_URL: PostgresDsn

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _use_psycopg_driver(cls, value: str | PostgresDsn) -> str:
        database_url = str(value)
        for scheme in ("postgres://", "postgresql://"):
            if database_url.startswith(scheme):
                return database_url.replace(scheme, "postgresql+psycopg://", 1)
        return database_url

    @property
    def LIBPQ_URL(self) -> str:
        """DATABASE_URL as psycopg takes it, without the name of the driver."""
        return str(self.DATABASE_URL).replace("+psycopg", "", 1)

    FIRST_SUPERUSER: EmailStr
    FIRST_SUPERUSER_PASSWORD: str

    # The ERP server, with one key to read and another to write
    ERP_URL: str = "http://erp:8000/mcp"
    ERP_READ_KEY: str = "dev-read-key-dev-read-key"
    ERP_WRITE_KEY: str = "dev-write-key-dev-write-key"
    # The fictitious buyer of docs/RULES.md
    BUYER_CNPJ: str = "11111111000111"
    OLLAMA_URL: str = "http://host.docker.internal:11434"
    MODEL_NAME: str = "qwen3.5:4b"
    # "recorded" never calls a model
    MODEL_MODE: Literal["live", "recorded"] = "recorded"
    # Where the API and the worker keep the files, on a volume they share
    FILES_DIR: Path = Path("/app/files")
    # An upload is opened before it is kept, and a file made to exhaust the
    # server ends at one of these. All are far above a real document
    UPLOAD_MAX_BYTES: int = 5_000_000
    UPLOAD_MAX_PAGES: int = 50  # pages of a PDF, tabs of a sheet
    XLSX_MAX_UNPACKED_BYTES: int = 20_000_000
    XLSX_MAX_PARTS: int = 200
    OPENING_SECONDS: float = 4  # a refusal is answered in under 5 seconds
    OPENING_MEMORY_MB: int = 1024  # of the process that opens the file
    EMBEDDING_MODEL: str = "embeddinggemma"
    # A passage of the policies below this closeness to a question is not an answer.
    # Chosen on the calibration questions only, see docs/DATA.md
    POLICY_MIN_CLOSENESS: float = 0.455

    def _check_default_secret(self, var_name: str, value: str | None) -> None:
        if value == "changethis":
            message = (
                f'The value of {var_name} is "changethis", '
                "for security, please change it, at least for deployments."
            )
            if self.FASTAPI_ENV == "development":
                warnings.warn(message, stacklevel=1)
            else:
                raise ValueError(message)

    @model_validator(mode="after")
    def _enforce_non_default_secrets(self) -> Self:
        self._check_default_secret("SECRET_KEY", self.SECRET_KEY)
        for host in self.DATABASE_URL.hosts():
            self._check_default_secret("DATABASE_URL password", host["password"])
        self._check_default_secret(
            "FIRST_SUPERUSER_PASSWORD", self.FIRST_SUPERUSER_PASSWORD
        )

        return self


settings = Settings()  # type: ignore # ty: ignore[unused-ignore-comment]
