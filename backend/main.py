
import asyncio
import json

import boto3

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum

from backend.config import settings

from backend.database import (
    create_action_job,
    create_email_job,
    create_workflow_and_job,
    get_chat_messages,
    get_workflow,
)

from backend.schemas import (
    ChatHistoryResponse,
    ChatMessageResponse,
    ClarificationRequest,
    EmailRequest,
    ResearchRequest,
    ResearchResponse,
    SearchSelectionRequest,
    WorkflowResult,
    WorkflowStatusResponse,
)


sqs = (
    boto3.client(
        "sqs",
        region_name=settings.aws_region,
    )
    if settings.sqs_queue_url
    else None
)


app = FastAPI(
    title="AI Research Assistant",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


async def publish_job(job_id: int):
    if sqs is None or not settings.sqs_queue_url:
        raise RuntimeError("SQS is not configured.")

    response = await asyncio.to_thread(
        sqs.send_message,
        QueueUrl=settings.sqs_queue_url,
        MessageBody=json.dumps({
            "job_id": job_id,
        }),
    )

    if not response.get("MessageId"):
        raise RuntimeError("SQS did not confirm message delivery.")

    return response["MessageId"]

@app.get("/health")
async def health():
    return {
        "status": "healthy",
    }


@app.post(
    "/research",
    response_model=ResearchResponse,
)
async def create_research(request: ResearchRequest):
    existing = await get_workflow(request.session_id)

    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="This session already exists.",
        )

    try:
        job_id = await create_workflow_and_job(
            session_id=request.session_id,
            topic=request.user_input,
            user_input=request.user_input,
        )

        await publish_job(job_id)

        return ResearchResponse(
            session_id=request.session_id,
            original_topic=request.user_input,
            status="queued",
            message="Research workflow submitted.",
        )

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Unable to submit the research job.",
        )


@app.post("/workflow/{session_id}/clarification")
async def submit_clarification(
    session_id: str,
    request: ClarificationRequest,
):
    workflow = await get_workflow(session_id)

    if workflow is None:
        raise HTTPException(
            404,
            "Workflow not found.",
        )

    previous = workflow.workflow_json or {}
    questions = previous.get(
        "clarifying_questions",
        [],
    )

    if len(request.answers) != len(questions):
        raise HTTPException(
            422,
            detail=(
                f"Expected {len(questions)} answers, "
                f"received {len(request.answers)}."
            ),
        )

    try:
        job_id = await create_action_job(
            session_id=session_id,
            expected_status="needs_clarification",
            action="clarification",
            payload={
                "answers": request.answers,
                "previous_status": "needs_clarification",
            },
            user_message="\n".join(
                f"{question}\nAnswer: {answer}"
                for question, answer in zip(
                    questions,
                    request.answers,
                )
            ),
            idempotency_key=request.idempotency_key,
        )

        await publish_job(job_id)

        return {
            "session_id": session_id,
            "status": "queued",
            "message": "Clarification answers submitted.",
        }

    except ValueError as exc:
        raise HTTPException(
            409,
            str(exc),
        )

    except Exception:
        raise HTTPException(
            503,
            "Unable to submit clarification.",
        )


@app.post("/workflow/{session_id}/selection")
async def submit_selection(
    session_id: str,
    request: SearchSelectionRequest,
):
    workflow = await get_workflow(session_id)

    if workflow is None:
        raise HTTPException(
            404,
            "Workflow not found.",
        )

    try:
        job_id = await create_action_job(
            session_id=session_id,
            expected_status="awaiting_selection",
            action="selection",
            payload={
                "selected_search_ids": request.selected_search_ids,
                "previous_status": "awaiting_selection",
            },
            user_message=(
                "Approved search IDs: "
                + ", ".join(
                    str(value)
                    for value in request.selected_search_ids
                )
            ),
            idempotency_key=request.idempotency_key,
        )

        await publish_job(job_id)

        return {
            "session_id": session_id,
            "status": "queued",
            "message": "Approved searches submitted.",
        }

    except ValueError as exc:
        raise HTTPException(
            409,
            str(exc),
        )

    except Exception:
        raise HTTPException(
            503,
            "Unable to submit approved searches.",
        )


@app.post("/workflow/{session_id}/message")
async def submit_message(session_id: str):
    raise HTTPException(
        400,
        detail=(
            "Use the clarification or selection endpoint "
            "when the workflow requests user input."
        ),
    )


@app.post("/workflow/{session_id}/email")
async def submit_email(
    session_id: str,
    request: EmailRequest,
):
    if request.confirm_send is not True:
        raise HTTPException(
            400,
            detail="You must explicitly confirm email delivery.",
        )

    try:
        job_id = await create_email_job(
            session_id=session_id,
            recipient_email=str(request.recipient_email),
            idempotency_key=request.idempotency_key,
        )

        await publish_job(job_id)

        return {
            "session_id": session_id,
            "status": "queued",
            "message": "Email delivery submitted.",
        }

    except ValueError as exc:
        raise HTTPException(
            409,
            str(exc),
        )

    except Exception:
        raise HTTPException(
            503,
            detail="Unable to submit email delivery.",
        )


@app.get(
    "/workflow/{session_id}",
    response_model=WorkflowStatusResponse,
)
async def workflow_status(session_id: str):
    workflow = await get_workflow(session_id)

    if workflow is None:
        raise HTTPException(
            404,
            "Workflow not found.",
        )

    result = None

    if workflow.workflow_json:
        result = WorkflowResult.model_validate(
            workflow.workflow_json
        )

    return WorkflowStatusResponse(
        session_id=workflow.session_id,
        original_topic=workflow.original_topic,
        status=workflow.status,
        workflow=result,
        error_message=workflow.error_message,
    )


@app.get(
    "/workflow/{session_id}/messages",
    response_model=ChatHistoryResponse,
)
async def chat_history(session_id: str):
    workflow = await get_workflow(session_id)

    if workflow is None:
        raise HTTPException(
            404,
            "Workflow not found.",
        )

    messages = await get_chat_messages(session_id)

    return ChatHistoryResponse(
        session_id=session_id,
        messages=[
            ChatMessageResponse(
                role=message.role,
                content=message.content,
                created_at=message.created_at.isoformat(),
            )
            for message in messages
        ],
    )


handler = Mangum(
    app,
    lifespan="off",
)
