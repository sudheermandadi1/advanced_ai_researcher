
from datetime import datetime, timezone, timedelta
from typing import Any
from sqlalchemy import exists
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
    update,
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

    worker_id: Mapped[str | None] = mapped_column(
        String(128), 
        nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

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


class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    job_id: Mapped[int] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(
        String(40),
        default="dispatch_job",
        nullable=False,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False,
        index=True,
    )
    attempts: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
        index=True,
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        nullable=False,
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )



class ResearchExecutionStep(Base):
    """
    Durable checkpoint for one unit of a research job.

    A search is identified by its approved search ID.
    The final report uses the fixed key "final".
    """

    __tablename__ = "research_execution_steps"

    __table_args__ = (
        UniqueConstraint(
            "job_id",
            "step_type",
            "step_key",
            name="uq_research_execution_step",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    job_id: Mapped[int] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    step_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    step_key: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="completed",
    )

    input_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    output_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    worker_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    fencing_token: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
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



def add_outbox_event(db, job: ResearchJob):
    db.add(OutboxEvent(
        job_id=job.id,
        event_type="dispatch_job",
        payload={"job_id": job.id},
        status="pending",
        available_at=utcnow(),
    ))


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
            await db.flush()
            add_outbox_event(db, job)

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
            await db.flush()
            add_outbox_event(db, job)
 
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
            await db.flush()
            add_outbox_event(db, job)

            await db.commit()
            await db.refresh(job)

            return job.id

        except Exception:
            await db.rollback()
            raise


async def claim_job(job_id: int, worker_id: str | None = None):
    worker_id = worker_id or "worker-legacy"
    now = utcnow()
    lease_seconds = getattr(settings, "job_lease_seconds", 120)
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                select(ResearchJob).where(
                    ResearchJob.id == job_id, ResearchJob.status == "queued"
                ).with_for_update(skip_locked=True)
            )
            job = result.scalar_one_or_none()
            if job is None:
                return None
            job.status = "running"
            job.attempts += 1
            job.fencing_token += 1
            job.worker_id = worker_id
            job.heartbeat_at = now
            job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        await db.refresh(job)
        return job


async def heartbeat_job(job_id: int, worker_id: str, fencing_token: int) -> bool:
    now = utcnow()
    lease_seconds = getattr(settings, "job_lease_seconds", 120)
    async with SessionLocal() as db:
        result = await db.execute(update(ResearchJob).where(
            ResearchJob.id == job_id, ResearchJob.status == "running",
            ResearchJob.worker_id == worker_id, ResearchJob.fencing_token == fencing_token,
            ResearchJob.lease_expires_at > now,
        ).values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=lease_seconds), updated_at=now))
        await db.commit()
        return result.rowcount == 1


async def update_workflow_for_claim(job_id: int, session_id: str, worker_id: str, fencing_token: int, status: str, workflow_json=None, error_message=None, assistant_message=None) -> bool:
    async with SessionLocal() as db:
        async with db.begin():
            owned = await db.execute(select(ResearchJob.id).where(
                ResearchJob.id == job_id, ResearchJob.status == "running",
                ResearchJob.worker_id == worker_id, ResearchJob.fencing_token == fencing_token,
                ResearchJob.lease_expires_at > utcnow(),
            ).with_for_update())
            if owned.scalar_one_or_none() is None:
                return False
            workflow = await db.get(ResearchWorkflow, session_id)
            if workflow is None:
                return False
            workflow.status = status
            workflow.error_message = error_message
            if workflow_json is not None:
                workflow.workflow_json = workflow_json
            if assistant_message:
                db.add(ChatMessage(session_id=session_id, role="assistant", content=assistant_message))
        return True


async def finish_job(job_id: int, status: str, worker_id: str, fencing_token: int) -> bool:
    now = utcnow()
    async with SessionLocal() as db:
        conditions = [
            ResearchJob.id == job_id, ResearchJob.status == "running",
            ResearchJob.worker_id == worker_id,
            ResearchJob.fencing_token == fencing_token,
            ResearchJob.lease_expires_at > now,
        ]
        result = await db.execute(update(ResearchJob).where(*conditions).values(
            status=status, worker_id=None, lease_expires_at=None, heartbeat_at=None, updated_at=now
        ))
        await db.commit()
        return result.rowcount == 1


async def retry_job(job_id: int, worker_id: str, fencing_token: int) -> bool:
    now = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            conditions = [
                ResearchJob.id == job_id, ResearchJob.status == "running",
                ResearchJob.worker_id == worker_id,
                ResearchJob.fencing_token == fencing_token,
                ResearchJob.lease_expires_at > now,
            ]
            result = await db.execute(update(ResearchJob).where(*conditions).values(
                status="queued", worker_id=None, lease_expires_at=None, heartbeat_at=None, updated_at=now
            ).returning(ResearchJob.id))
            if result.scalar_one_or_none() is None:
                return False
            job = await db.get(ResearchJob, job_id)
            if job and job.job_type != "email": 
                add_outbox_event(db, job)
        return True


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
            await db.flush()
            add_outbox_event(db, job)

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


async def transition_claimed_job(
    job_id: int, session_id: str, worker_id: str, fencing_token: int,
    job_status: str, workflow_status: str, workflow_json=None,
    error_message=None, assistant_message=None, enqueue_again: bool = False,
) -> bool:
    """Atomically persist workflow state, job state, and optional retry outbox."""
    now = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(select(ResearchJob).where(
                ResearchJob.id == job_id, ResearchJob.status == "running",
                ResearchJob.worker_id == worker_id, ResearchJob.fencing_token == fencing_token,
                ResearchJob.lease_expires_at > now,
            ).with_for_update())
            job = result.scalar_one_or_none()
            if job is None:
                return False
            workflow = await db.get(ResearchWorkflow, session_id)
            if workflow is None:
                return False
            workflow.status = workflow_status
            workflow.error_message = error_message
            if workflow_json is not None:
                workflow.workflow_json = workflow_json
            if assistant_message:
                db.add(ChatMessage(session_id=session_id, role="assistant", content=assistant_message))
            job.status = job_status
            job.worker_id = None
            job.lease_expires_at = None
            job.heartbeat_at = None
            job.updated_at = now
            if enqueue_again:
                if job.job_type == "email":
                    raise ValueError("Email jobs must never be automatically requeued.")
                add_outbox_event(db, job)
        return True


async def recover_expired_jobs() -> dict[str, int]:
    now = utcnow()

    recovered = 0
    failed = 0
    email_uncertain = 0

    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                select(ResearchJob)
                .where(
                    ResearchJob.status == "running",
                    ResearchJob.lease_expires_at.is_not(None),
                    ResearchJob.lease_expires_at <= now,
                )
                .with_for_update(skip_locked=True)
            )

            for job in result.scalars().all():
                workflow = await db.get(
                    ResearchWorkflow,
                    job.session_id,
                )

                # Remove the expired worker ownership.
                job.worker_id = None
                job.lease_expires_at = None
                job.heartbeat_at = None

                if job.job_type == "email":
                    # Never automatically retry uncertain email delivery.
                    job.status = "failed"
                    email_uncertain += 1

                    if workflow:
                        workflow.status = "failed"
                        workflow.error_message = (
                            "Email delivery outcome is uncertain; "
                            "automatic retry was prevented."
                        )

                    db.add(
                        ChatMessage(
                            session_id=job.session_id,
                            role="assistant",
                            content=(
                                "Email delivery could not be confirmed. "
                                "Please check the recipient inbox before "
                                "requesting another delivery."
                            ),
                        )
                    )

                elif job.attempts < getattr(
                    settings,
                    "max_job_attempts",
                    3,
                ):
                    # Requeue the same logical job.
                    job.status = "queued"
                    recovered += 1

                    # Create a new dispatch event.
                    add_outbox_event(db, job)

                    if workflow:
                        workflow.status = "queued"
                        workflow.error_message = None

                else:
                    job.status = "failed"
                    failed += 1

                    if workflow:
                        workflow.status = "failed"
                        workflow.error_message = (
                            "Research job lease expired "
                            "after maximum attempts."
                        )

                    db.add(
                        ChatMessage(
                            session_id=job.session_id,
                            role="assistant",
                            content=(
                                "The research workflow failed after "
                                "multiple attempts. Please try again."
                            ),
                        )
                    )

    return {
        "recovered": recovered,
        "failed": failed,
        "email_uncertain": email_uncertain,
    }


async def claim_outbox_batch(limit: int = 50):
    now = utcnow()
    lock_seconds = 60

    async with SessionLocal() as db:
        async with db.begin():

            # Pending events for jobs that are no longer queued
            # are no longer needed for dispatch.
            stale_events = exists().where(
                ResearchJob.id == OutboxEvent.job_id,
                ResearchJob.status != "queued",
            )

            await db.execute(
                update(OutboxEvent)
                .where(
                    OutboxEvent.status == "pending",
                    stale_events,
                )
                .values(
                    status="published",
                    published_at=now,
                    locked_until=None,
                    last_error=None,
                )
            )

            # Claim only events whose jobs are currently queued.
            result = await db.execute(
                select(OutboxEvent)
                .join(
                    ResearchJob,
                    ResearchJob.id == OutboxEvent.job_id,
                )
                .where(
                    OutboxEvent.status == "pending",
                    OutboxEvent.available_at <= now,
                    ResearchJob.status == "queued",
                    (
                        OutboxEvent.locked_until.is_(None)
                        | (OutboxEvent.locked_until <= now)
                    ),
                )
                .order_by(OutboxEvent.id)
                .limit(limit)
                .with_for_update(
                    of=OutboxEvent,
                    skip_locked=True,
                )
            )

            events = list(result.scalars().all())

            for event in events:
                event.locked_until = now + timedelta(
                    seconds=lock_seconds
                )
                event.attempts += 1

            return [
                (event.id, event.payload)
                for event in events
            ]


async def mark_outbox_published_for_job(job_id: int) -> int:
    """
    Mark all pending dispatch events for a job as published.

    Used after immediate API-to-SQS publishing succeeds.
    """

    now = utcnow()

    async with SessionLocal() as db:
        result = await db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.job_id == job_id,
                OutboxEvent.event_type == "dispatch_job",
                OutboxEvent.status == "pending",
            )
            .values(
                status="published",
                published_at=now,
                locked_until=None,
                last_error=None,
            )
        )

        await db.commit()

        return result.rowcount or 0


async def mark_outbox_published(event_id: int) -> bool:
    """
    Mark the event's job dispatch as published.

    Once one dispatch for a job succeeds, other pending
    dispatch events for that same job are unnecessary.
    """

    async with SessionLocal() as db:
        async with db.begin():

            event = await db.get(
                OutboxEvent,
                event_id,
            )

            if event is None:
                return False

            job_id = event.job_id

            result = await db.execute(
                update(OutboxEvent)
                .where(
                    OutboxEvent.job_id == job_id,
                    OutboxEvent.event_type == "dispatch_job",
                    OutboxEvent.status == "pending",
                )
                .values(
                    status="published",
                    published_at=utcnow(),
                    locked_until=None,
                    last_error=None,
                )
            )

            return (result.rowcount or 0) > 0


async def mark_outbox_failed(
    event_id: int,
    error: str,
):
    """
    Keep a failed dispatch pending for a later retry.

    Do not reset an event that has already been published.
    """

    async with SessionLocal() as db:
        async with db.begin():

            event = await db.get(
                OutboxEvent,
                event_id,
            )

            if event is None:
                return

            if event.status != "pending":
                return

            delay = min(
                300,
                2 ** min(event.attempts, 8),
            )

            event.available_at = (
                utcnow() + timedelta(seconds=delay)
            )

            event.locked_until = None
            event.last_error = error[:2000]



async def get_completed_execution_step(
    job_id: int,
    step_type: str,
    step_key: str,
) -> dict[str, Any] | None:
    """Return a previously committed checkpoint output, if one exists."""

    async with SessionLocal() as db:
        result = await db.execute(
            select(ResearchExecutionStep).where(
                ResearchExecutionStep.job_id == job_id,
                ResearchExecutionStep.step_type == step_type,
                ResearchExecutionStep.step_key == step_key,
                ResearchExecutionStep.status == "completed",
            )
        )

        step = result.scalar_one_or_none()

        return dict(step.output_data) if step is not None else None



async def save_execution_step(
    job_id: int,
    worker_id: str,
    fencing_token: int,
    step_type: str,
    step_key: str,
    input_data: dict[str, Any],
    output_data: dict[str, Any],
) -> dict[str, Any]:

    now = utcnow()

    async with SessionLocal() as db:
        async with db.begin():

            job_result = await db.execute(
                select(ResearchJob)
                .where(
                    ResearchJob.id == job_id,
                    ResearchJob.status == "running",
                    ResearchJob.worker_id == worker_id,
                    ResearchJob.fencing_token == fencing_token,
                    ResearchJob.lease_expires_at > now,
                )
                .with_for_update()
            )

            job = job_result.scalar_one_or_none()

            if job is None:
                raise RuntimeError(
                    f"Job {job_id} lease ownership was lost; "
                    "checkpoint was not saved."
                )

            step_result = await db.execute(
                select(ResearchExecutionStep)
                .where(
                    ResearchExecutionStep.job_id == job_id,
                    ResearchExecutionStep.step_type == step_type,
                    ResearchExecutionStep.step_key == step_key,
                )
                .with_for_update()
            )

            step = step_result.scalar_one_or_none()

            if step is not None:
                if step.status != "completed":
                    raise RuntimeError(
                        "Unexpected incomplete checkpoint found."
                    )

                if step.input_data != input_data:
                    raise ValueError(
                        "An existing checkpoint has different input data."
                    )

                return dict(step.output_data)

            step = ResearchExecutionStep(
                job_id=job_id,
                step_type=step_type,
                step_key=step_key,
                status="completed",
                input_data=input_data,
                output_data=output_data,
                worker_id=worker_id,
                fencing_token=fencing_token,
                created_at=now,
                updated_at=now,
            )

            db.add(step)

            return dict(output_data)


async def get_execution_step_statuses(
    job_id: int,
) -> list[dict[str, Any]]:
    """Return checkpoint metadata for diagnostics and tests."""

    async with SessionLocal() as db:
        result = await db.execute(
            select(ResearchExecutionStep)
            .where(
                ResearchExecutionStep.job_id == job_id
            )
            .order_by(
                ResearchExecutionStep.step_type,
                ResearchExecutionStep.step_key,
            )
        )

        return [
            {
                "step_type": step.step_type,
                "step_key": step.step_key,
                "status": step.status,
                "worker_id": step.worker_id,
                "fencing_token": step.fencing_token,
                "updated_at": step.updated_at.isoformat(),
            }
            for step in result.scalars().all()
        ]


async def get_research_execution_progress(
    job_id: int,
) -> dict[str, Any]:


    async with SessionLocal() as db:
        result = await db.execute(
            select(ResearchExecutionStep).where(
                ResearchExecutionStep.job_id == job_id,
                ResearchExecutionStep.status == "completed",
            )
        )

        steps = result.scalars().all()

    search_results = {}
    final_report = None
    final_report_input = None

    for step in steps:
        if step.step_type == "search":
            search_results[int(step.step_key)] = dict(
                step.output_data
            )

        elif (
            step.step_type == "report"
            and step.step_key == "final"
        ):
            final_report = dict(step.output_data)
            final_report_input = dict(step.input_data)

    return {
        "search_results": search_results,
        "final_report": final_report,
        "final_report_input": final_report_input,
    }