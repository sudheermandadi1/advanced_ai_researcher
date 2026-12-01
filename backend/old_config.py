
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "")

    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")

    aws_region: str = os.getenv(
        "AWS_REGION",
        "eu-central-1",
    )

    sqs_queue_url: str = os.getenv(
        "SQS_QUEUE_URL",
        "",
    )

    manager_model: str = os.getenv(
        "MANAGER_MODEL",
        "gpt-5-mini",
    )

    planner_model: str = os.getenv(
        "PLANNER_MODEL",
        "gpt-5-mini",
    )

    search_model: str = os.getenv(
        "SEARCH_MODEL",
        "gpt-5-mini",
    )

    writer_model: str = os.getenv(
        "WRITER_MODEL",
        "gpt-5-mini",
    )

    email_model: str = os.getenv(
        "EMAIL_MODEL",
        "gpt-5-mini",
    )

    email_address: str = os.getenv(
        "EMAIL_ADDRESS",
        "",
    )

    email_app_password: str = os.getenv(
        "EMAIL_APP_PASSWORD",
        "",
    )

    email_smtp_server: str = os.getenv(
        "EMAIL_SMTP_SERVER",
        "smtp.gmail.com",
    )

    email_smtp_port: int = int(
        os.getenv("EMAIL_SMTP_PORT", "587")
    )

    max_searches: int = int(
        os.getenv("MAX_SEARCHES", "6")
    )

    max_agent_turns: int = int(
        os.getenv("MAX_AGENT_TURNS", "20")
    )

    cors_origins: list[str] = tuple(
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:8501",
        ).split(",")
        if origin.strip()
    )


settings = Settings()


if not settings.database_url:
    raise RuntimeError("DATABASE_URL is not configured.")

if not settings.openai_api_key:
    raise RuntimeError("OPENAI_API_KEY is not configured.")
