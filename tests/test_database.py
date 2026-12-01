
import pytest

from sqlalchemy import select

from backend.database import (
    SessionLocal,
    engine,
    ResearchWorkflow,
    ResearchJob,
    OutboxEvent,
    create_workflow_and_job,
    get_workflow,
    get_chat_messages,
    update_workflow,
    create_action_job,
    claim_job,
    finish_job,
    retry_job,
    create_email_job,
)


async def prepare_selection(session_id):

    await create_workflow_and_job(
        session_id,
        "Research AI agents",
        "Research AI agents",
    )

    async with SessionLocal() as db:
        workflow = await db.get(
            ResearchWorkflow,
            session_id,
        )

        workflow.status = "awaiting_selection"

        workflow.workflow_json = {
            "status": "awaiting_selection",
            "proposed_searches": [
                {
                    "id": 1,
                    "query": "AI agent architecture",
                    "reason": "Understand architecture",
                },
                {
                    "id": 2,
                    "query": "AI agent security",
                    "reason": "Understand security",
                },
            ],
        }

        await db.commit()


@pytest.mark.asyncio
async def test_database_connection():

    async with engine.connect() as connection:
        result = await connection.exec_driver_sql(
            "SELECT 1"
        )

        assert result.scalar_one() == 1


@pytest.mark.asyncio
async def test_create_workflow_and_job(session_id):

    job_id = await create_workflow_and_job(
        session_id,
        "Research LLMs",
        "Research LLMs",
    )

    workflow = await get_workflow(session_id)

    assert job_id > 0
    assert workflow is not None
    assert workflow.status == "queued"
    async with SessionLocal() as db:
        from sqlalchemy import select
        events = await db.execute(select(OutboxEvent).where(OutboxEvent.job_id == job_id))
        assert len(list(events.scalars().all())) == 1


@pytest.mark.asyncio
async def test_chat_message_persistence(session_id):

    await create_workflow_and_job(
        session_id,
        "Research RAG",
        "Explain RAG architecture",
    )

    messages = await get_chat_messages(session_id)

    assert len(messages) == 1
    assert messages[0].role == "user"
    assert messages[0].content == "Explain RAG architecture"


@pytest.mark.asyncio
async def test_update_workflow(session_id):

    await create_workflow_and_job(
        session_id,
        "Research agents",
        "Research agents",
    )

    await update_workflow(
        session_id=session_id,
        status="awaiting_selection",
        workflow_json={
            "status": "awaiting_selection",
            "proposed_searches": [],
        },
        assistant_message="Select your searches.",
    )

    workflow = await get_workflow(session_id)

    assert workflow.status == "awaiting_selection"
    assert workflow.workflow_json["status"] == "awaiting_selection"

    messages = await get_chat_messages(session_id)

    assert messages[-1].role == "assistant"


@pytest.mark.asyncio
async def test_create_action_job_approves_selected_searches(
    session_id,
):

    await prepare_selection(session_id)

    job_id = await create_action_job(
        session_id=session_id,
        expected_status="awaiting_selection",
        action="selection",
        payload={
            "selected_search_ids": [1],
        },
        user_message="Select search 1",
        idempotency_key=f"{session_id}:selection",
    )

    async with SessionLocal() as db:
        job = await db.get(ResearchJob, job_id)

    assert job.payload["approved_searches"] == [
        {
            "id": 1,
            "query": "AI agent architecture",
            "reason": "Understand architecture",
        }
    ]


@pytest.mark.asyncio
async def test_invalid_search_selection_rejected(session_id):

    await prepare_selection(session_id)

    with pytest.raises(ValueError):
        await create_action_job(
            session_id=session_id,
            expected_status="awaiting_selection",
            action="selection",
            payload={
                "selected_search_ids": [99],
            },
            user_message="Invalid selection",
            idempotency_key=f"{session_id}:invalid",
        )


@pytest.mark.asyncio
async def test_action_job_idempotency(session_id):

    await prepare_selection(session_id)

    first_id = await create_action_job(
        session_id=session_id,
        expected_status="awaiting_selection",
        action="selection",
        payload={
            "selected_search_ids": [1],
        },
        user_message="Select search 1",
        idempotency_key=f"{session_id}:selection",
    )

    second_id = await create_action_job(
        session_id=session_id,
        expected_status="awaiting_selection",
        action="selection",
        payload={
            "selected_search_ids": [1],
        },
        user_message="Select search 1",
        idempotency_key=f"{session_id}:selection",
    )

    assert first_id == second_id


@pytest.mark.asyncio
async def test_claim_job_increments_attempts(session_id):

    job_id = await create_workflow_and_job(
        session_id,
        "Research agents",
        "Research agents",
    )

    job = await claim_job(job_id)

    assert job.status == "running"
    assert job.attempts == 1
    assert job.fencing_token == 1
    assert job.worker_id is not None
    assert job.lease_expires_at is not None


@pytest.mark.asyncio
async def test_duplicate_job_claim_rejected(session_id):

    job_id = await create_workflow_and_job(
        session_id,
        "Research agents",
        "Research agents",
    )

    first = await claim_job(job_id)
    second = await claim_job(job_id)

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_finish_and_retry_job(session_id):

    first_id = await create_workflow_and_job(
        session_id,
        "Research topic one",
        "Research topic one",
    )

    second_id = await create_workflow_and_job(
        f"{session_id}-second",
        "Research topic two",
        "Research topic two",
    )

    first_claim = await claim_job(first_id)
    second_claim = await claim_job(second_id)

    await finish_job(first_id, "completed", first_claim.worker_id, first_claim.fencing_token)
    await retry_job(second_id, second_claim.worker_id, second_claim.fencing_token)

    async with SessionLocal() as db:
        completed = await db.get(ResearchJob, first_id)
        retried = await db.get(ResearchJob, second_id)

    assert completed.status == "completed"
    assert retried.status == "queued"


@pytest.mark.asyncio
async def test_create_authorized_email_job(session_id):

    await create_workflow_and_job(
        session_id,
        "Research AI agents",
        "Research AI agents",
    )

    async with SessionLocal() as db:
        workflow = await db.get(
            ResearchWorkflow,
            session_id,
        )

        workflow.status = "awaiting_email"
        workflow.workflow_json = {
            "status": "awaiting_email",
            "short_summary": "Research summary",
            "markdown_report": "# Research report",
        }

        await db.commit()

    job_id = await create_email_job(
        session_id=session_id,
        recipient_email="test@example.com",
        idempotency_key=f"{session_id}:email",
    )

    async with SessionLocal() as db:
        job = await db.get(ResearchJob, job_id)

    assert job.job_type == "email"
    assert job.payload["email_authorized"] is True
    assert job.payload["recipient_email"] == "test@example.com"


@pytest.mark.asyncio
async def test_email_job_rejects_missing_report(session_id):

    await create_workflow_and_job(
        session_id,
        "Research AI agents",
        "Research AI agents",
    )

    async with SessionLocal() as db:
        workflow = await db.get(
            ResearchWorkflow,
            session_id,
        )

        workflow.status = "awaiting_email"
        workflow.workflow_json = {
            "status": "awaiting_email",
            "short_summary": "",
            "markdown_report": "",
        }

        await db.commit()

    with pytest.raises(ValueError):
        await create_email_job(
            session_id=session_id,
            recipient_email="test@example.com",
            idempotency_key=f"{session_id}:email",
        )
