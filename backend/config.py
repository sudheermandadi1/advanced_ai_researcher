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
    aws_region: str = os.getenv("AWS_REGION", "eu-central-1")
    sqs_queue_url: str = os.getenv("SQS_QUEUE_URL", "")
    manager_model: str = os.getenv("MANAGER_MODEL", "gpt-5-mini")
    planner_model: str = os.getenv("PLANNER_MODEL", "gpt-5-mini")
    search_model: str = os.getenv("SEARCH_MODEL", "gpt-5-mini")
    writer_model: str = os.getenv("WRITER_MODEL", "gpt-5-mini")
    email_model: str = os.getenv("EMAIL_MODEL", "gpt-5-mini")
    email_address: str = os.getenv("EMAIL_ADDRESS", "")
    email_app_password: str = os.getenv("EMAIL_APP_PASSWORD", "")
    email_smtp_server: str = os.getenv("EMAIL_SMTP_SERVER", "smtp.gmail.com")
    email_smtp_port: int = int(os.getenv("EMAIL_SMTP_PORT", "587"))
    max_searches: int = int(os.getenv("MAX_SEARCHES", "6"))
    max_agent_turns: int = int(os.getenv("MAX_AGENT_TURNS", "20"))
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:8501").split(",")
        if origin.strip()
    )
    job_lease_seconds: int = int(os.getenv("JOB_LEASE_SECONDS", "120"))
    job_heartbeat_seconds: int = int(os.getenv("JOB_HEARTBEAT_SECONDS", "30"))
    max_job_attempts: int = int(os.getenv("MAX_JOB_ATTEMPTS", "3"))


settings = Settings()

if not settings.database_url:
    raise RuntimeError("DATABASE_URL is not configured.")
if not settings.openai_api_key:
    raise RuntimeError("OPENAI_API_KEY is not configured.")
if settings.job_lease_seconds <= 0 or settings.job_heartbeat_seconds <= 0:
    raise RuntimeError("Job lease and heartbeat settings must be positive.")
if settings.job_heartbeat_seconds >= settings.job_lease_seconds:
    raise RuntimeError("JOB_HEARTBEAT_SECONDS must be lower than JOB_LEASE_SECONDS.")
if settings.max_job_attempts <= 0:
    raise RuntimeError("MAX_JOB_ATTEMPTS must be positive.")
