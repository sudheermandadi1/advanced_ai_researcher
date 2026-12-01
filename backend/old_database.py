
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
)
from sqlalchemy.pool import NullPool

from backend.config import settings


engine = create_async_engine(
    settings.database_url,
    poolclass=NullPool,
    pool_pre_ping=True,
)

SessionLocal = async_sessionmaker(
    engine,
    expire_on_commit=False,
)


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ResearchWorkflow(Base):
    __tablename__ = "research_workflows"

    session_id: Mapped[str] = mapped_column(
        String(128),
        primary_key=True,
    )

    original_topic: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="queued",
    )

    workflow_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class ResearchJob(Base):
    __tablename__ = "research_jobs"

    __table_args__ = (
        UniqueConstraint(
                "idempotency_key",
            name="uq_research_jobs_idempotency",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    session_id: Mapped[str] = mapped_column(
        ForeignKey(
            "research_workflows.session_id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    job_type: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="queued",
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    session_id: Mapped[str] = mapped_column(
        ForeignKey(
            "research_workflows.session_id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    print(
        "Database initialized:",
        engine.url.render_as_string(hide_password=True),
    )


async def close_db():
    await engine.dispose()


async def create_workflow_and_job(
    session_id: str,
    topic: str,
    user_input: str,
):
    async with SessionLocal() as db:
        try:
            workflow = ResearchWorkflow(
                session_id=session_id,
                original_topic=topic,
                status="queued",
            )

            db.add(workflow)
            await db.flush()

            job = ResearchJob(
                session_id=session_id,
                job_type="research",
                payload={
                    "action": "initial",
                    "user_input": user_input,
                },
                status="queued",
                idempotency_key=f"{session_id}:initial",
            )

            message = ChatMessage(
                session_id=session_id,
                role="user",
                content=user_input,
            )

            db.add_all([job, message])

            await db.commit()
            await db.refresh(job)

            return job.id

        except Exception:
            await db.rollback()
            raise


async def get_workflow(session_id: str):
    async with SessionLocal() as db:
        return await db.get(
            ResearchWorkflow,
            session_id,
        )


async def get_chat_messages(session_id: str):
    async with SessionLocal() as db:
        result = await db.execute(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == session_id
            )
            .order_by(ChatMessage.created_at.asc())
        )

        return list(result.scalars().all())


async def update_workflow(
    session_id: str,
    status: str,
    workflow_json=None,
    error_message=None,
    assistant_message=None,
):
    async with SessionLocal() as db:
        try:
            workflow = await db.get(
                ResearchWorkflow,
                session_id,
            )

            if workflow is None:
                return

            workflow.status = status
            workflow.error_message = error_message

            if workflow_json is not None:
                workflow.workflow_json = workflow_json

            if assistant_message:
                db.add(
                    ChatMessage(
                        session_id=session_id,
                        role="assistant",
                        content=assistant_message,
                    )
                )

            await db.commit()

        except Exception:
            await db.rollback()
            raise


async def get_existing_job(
    db,
    idempotency_key: str,
):
    result = await db.execute(
        select(ResearchJob).where(
            ResearchJob.idempotency_key == idempotency_key
        )
    )

    return result.scalar_one_or_none()


async def create_action_job(
    session_id: str,
    expected_status: str,
    action: str,
    payload: dict,
    user_message: str,
    idempotency_key: str,
):
    async with SessionLocal() as db:
        try:
            result = await db.execute(
                select(ResearchWorkflow)
                .where(
                    ResearchWorkflow.session_id == session_id
                )
                .with_for_update()
            )

            workflow = result.scalar_one_or_none()

            if workflow is None:
                raise ValueError("Workflow does not exist.")

            existing_job = await get_existing_job(
                db,
                idempotency_key,
            )

            if existing_job is not None:
                if (
                    existing_job.session_id != session_id
                    or existing_job.job_type != "research"
                    or existing_job.payload.get("action") != action
                ):
                    raise ValueError(
                        "Idempotency key belongs to another operation."
                    )

                for key, value in payload.items():
                    if existing_job.payload.get(key) != value:
                        raise ValueError(
                            "Idempotency key was reused with different input."
                        )

                await db.commit()
                return existing_job.id

            if workflow.status != expected_status:
                raise ValueError(
                    f"Workflow is {workflow.status}; "
                    f"expected {expected_status}."
                )

            job_payload = {
                "action": action,
                **payload,
            }

            if action == "selection":
                saved = workflow.workflow_json or {}

                proposed = saved.get(
                    "proposed_searches",
                    [],
                )

                proposed_by_id = {
                    int(item["id"]): item
                    for item in proposed
                }

                selected_ids = payload.get(
                    "selected_search_ids",
                    [],
                )

                if not selected_ids:
                    raise ValueError(
                        "At least one search must be selected."
                    )

                invalid_ids = (
                    set(selected_ids) - set(proposed_by_id)
                )

                if invalid_ids:
                    raise ValueError(
                        f"Invalid search IDs: {sorted(invalid_ids)}"
                    )

                approved_searches = [
                    proposed_by_id[search_id]
                    for search_id in selected_ids
                ]

                job_payload["approved_searches"] = (
                    approved_searches
                )

            job = ResearchJob(
                session_id=session_id,
                job_type="research",
                payload=job_payload,
                status="queued",
                idempotency_key=idempotency_key,
            )

            workflow.status = "queued"
            workflow.error_message = None

            db.add(job)

            db.add(
                ChatMessage(
                    session_id=session_id,
                    role="user",
                    content=user_message,
                )
            )

            await db.commit()
            await db.refresh(job)

            return job.id

        except Exception:
            await db.rollback()
            raise


async def enqueue_job(
    session_id: str,
    job_type: str,
    payload: dict,
    idempotency_key: str,
):
    async with SessionLocal() as db:
        try:
            job = ResearchJob(
                session_id=session_id,
                job_type=job_type,
                payload=payload,
                status="queued",
                idempotency_key=idempotency_key,
            )

            db.add(job)

            await db.commit()
            await db.refresh(job)

            return job.id

        except Exception:
            await db.rollback()
            raise


async def claim_job(job_id: int):
    async with SessionLocal() as db:
        try:
            result = await db.execute(
                select(ResearchJob)
                .where(
                    ResearchJob.id == job_id,
                    ResearchJob.status == "queued",
                )
                .with_for_update(skip_locked=True)
            )

            job = result.scalar_one_or_none()

            if job is None:
                return None

            job.status = "running"
            job.attempts += 1

            await db.commit()
            await db.refresh(job)

            return job

        except Exception:
            await db.rollback()
            raise


async def finish_job(
    job_id: int,
    status: str,
):
    async with SessionLocal() as db:
        try:
            job = await db.get(
                ResearchJob,
                job_id,
            )

            if job:
                job.status = status
                await db.commit()

        except Exception:
            await db.rollback()
            raise


async def retry_job(job_id: int):
    async with SessionLocal() as db:
        try:
            job = await db.get(
                ResearchJob,
                job_id,
            )

            if job:
                job.status = "queued"
                await db.commit()

        except Exception:
            await db.rollback()
            raise


async def create_email_job(
    session_id: str,
    recipient_email: str,
    idempotency_key: str,
):
    async with SessionLocal() as db:
        try:
            result = await db.execute(
                select(ResearchWorkflow)
                .where(
                    ResearchWorkflow.session_id == session_id
                )
                .with_for_update()
            )

            workflow = result.scalar_one_or_none()

            if workflow is None:
                raise ValueError("Workflow does not exist.")

            existing_job = await get_existing_job(
                db,
                idempotency_key,
            )

            if existing_job is not None:
                if (
                    existing_job.session_id != session_id
                    or existing_job.job_type != "email"
                ):
                    raise ValueError(
                        "Idempotency key belongs to another operation."
                    )

                if (
                    existing_job.payload.get("recipient_email", "").lower()
                    != recipient_email.lower()
                ):
                    raise ValueError(
                        "Idempotency key was reused with a different recipient."
                    )

                await db.commit()
                return existing_job.id

            if workflow.status != "awaiting_email":
                raise ValueError(
                    f"Email is not expected. "
                    f"Current status: {workflow.status}"
                )

            saved_workflow = workflow.workflow_json or {}

            if saved_workflow.get("status") != "awaiting_email":
                raise ValueError(
                    "Saved workflow is not awaiting email delivery."
                )

            if not saved_workflow.get("markdown_report"):
                raise ValueError(
                    "Cannot send email because the report is missing."
                )

            if not saved_workflow.get("short_summary"):
                raise ValueError(
                    "Cannot send email because the summary is missing."
                )

            job = ResearchJob(
                session_id=session_id,
                job_type="email",
                payload={
                    "email_authorized": True,
                    "recipient_email": recipient_email,
                },
                status="queued",
                idempotency_key=idempotency_key,
            )

            workflow.status = "queued"
            workflow.error_message = None

            db.add(job)

            db.add(
                ChatMessage(
                    session_id=session_id,
                    role="user",
                    content=(
                        "Confirmed email delivery to "
                        f"{recipient_email}."
                    ),
                )
            )

            await db.commit()
            await db.refresh(job)

            return job.id

        except Exception:
            await db.rollback()
            raise
