import asyncio
import json
import logging

from agents import Runner
from agents.extensions.memory import SQLAlchemySession

from backend.config import settings
from backend.database import (
    claim_job,
    engine,
    finish_job,
    get_workflow,
    retry_job,
    update_workflow,
)
from backend.research_manager import research_manager
from backend.schemas import WorkflowResult


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

MAX_ATTEMPTS = 3


def build_manager_input(
    job_type: str,
    payload: dict,
    workflow,
):
    previous = workflow.workflow_json or {}

    if job_type == "email":
        recipient_email = payload.get("recipient_email")

        context = {
            "action": "email",
            "original_topic": workflow.original_topic,
            "previous_workflow": previous,
            "email_authorized": (
                payload.get("email_authorized") is True
            ),
            "authorized_email": recipient_email,
            "report_data": {
                "short_summary": previous.get(
                    "short_summary",
                    "",
                ),
                "markdown_report": previous.get(
                    "markdown_report",
                    "",
                ),
            },
        }

        user_input = json.dumps({
            "recipient_email": recipient_email,
            "original_topic": workflow.original_topic,
        })

    elif job_type == "research":
        action = payload.get("action", "initial")

        context = {
            "action": action,
            "original_topic": workflow.original_topic,
            "previous_workflow": previous,
            "previous_status": payload.get("previous_status"),
            "clarification_answers": payload.get("answers", []),
            "approved_searches": payload.get(
                "approved_searches",
                [],
            ),
            "email_authorized": False,
            "email_input_required": False,
        }

        if action == "initial":
            user_input = payload["user_input"]

        elif action == "clarification":
            user_input = json.dumps({
                "original_topic": workflow.original_topic,
                "clarification_answers": payload["answers"],
                "previous_questions": previous.get(
                    "clarifying_questions",
                    [],
                ),
            })

        elif action == "selection":
            approved_searches = payload.get(
                "approved_searches",
                [],
            )

            if not approved_searches:
                raise ValueError(
                    "No approved searches were provided."
                )

            user_input = json.dumps({
                "original_topic": workflow.original_topic,
                "approved_searches": approved_searches,
            })

        else:
            raise ValueError(
                f"Unknown research action: {action}"
            )

    else:
        raise ValueError(
            f"Unsupported job type: {job_type}"
        )

    prompt = f"""
Execute the research workflow using the supplied action.

Action:
{context["action"]}

Original topic:
{workflow.original_topic}

User input:
{user_input}

Trusted workflow context:
{json.dumps(context, ensure_ascii=False)}

Follow the instructions for this action.
Return the required structured WorkflowResult.
"""

    return prompt, context


async def process_record(job_id: int) -> bool:
    """
    Process one database job.

    Returns:
        True: research job should be retried by SQS.
        False: processing is finished.
    """

    job = await claim_job(job_id)

    if job is None:
        logger.info(
            "Job %s is not queued. Skipping duplicate delivery.",
            job_id,
        )
        return False

    try:
        workflow = await get_workflow(job.session_id)

        if workflow is None:
            await finish_job(job_id, "failed")
            return False

        payload = job.payload or {}

        if job.job_type == "email":
            if payload.get("email_authorized") is not True:
                raise PermissionError(
                    "Email authorization is missing."
                )

            recipient_email = payload.get("recipient_email")

            if not recipient_email:
                raise ValueError(
                    "Authorized recipient email is missing."
                )

            if workflow.status != "queued":
                raise ValueError(
                    f"Unexpected workflow state: {workflow.status}"
                )

            previous = workflow.workflow_json or {}

            if previous.get("status") != "awaiting_email":
                raise ValueError(
                    "Workflow is not awaiting email delivery."
                )

            if not previous.get("markdown_report"):
                raise ValueError("Research report is missing.")

            if not previous.get("short_summary"):
                raise ValueError("Research summary is missing.")

        elif job.job_type != "research":
            raise ValueError(
                f"Unsupported job type: {job.job_type}"
            )

        prompt, context = build_manager_input(
            job.job_type,
            payload,
            workflow,
        )

        await update_workflow(
            session_id=job.session_id,
            status="running",
            error_message=None,
        )

        session = SQLAlchemySession(
            session_id=job.session_id,
            engine=engine,
            create_tables=True,
        )

        result = await Runner.run(
            research_manager,
            prompt,
            context=context,
            session=session,
            max_turns=settings.max_agent_turns,
        )

        if result.final_output is None:
            raise ValueError(
                "Research Manager returned no output."
            )

        final_result = WorkflowResult.model_validate(
            result.final_output
        )

        if final_result.status == "failed":
            raise RuntimeError(
                final_result.message or "Research workflow failed."
            )

        if job.job_type == "email":
            if (
                final_result.status != "completed"
                or final_result.email_status != "sent"
            ):
                raise RuntimeError(
                    "Email delivery was not confirmed by the Email Agent."
                )

        await update_workflow(
            session_id=job.session_id,
            status=final_result.status,
            workflow_json=final_result.model_dump(mode="json"),
            error_message=None,
            assistant_message=(
                final_result.message
                or final_result.short_summary
                or final_result.status
            ),
        )

        await finish_job(job_id, "completed")

        return False

    except Exception as exc:
        logger.exception(
            "Job %s failed.",
            job_id,
        )

        # Never automatically retry email delivery.
        if job.job_type == "email":
            try:
                await update_workflow(
                    session_id=job.session_id,
                    status="failed",
                    error_message=str(exc),
                    assistant_message=(
                        "Email delivery could not be confirmed. "
                        "Please check the recipient inbox before "
                        "requesting another delivery."
                    ),
                )

                await finish_job(job_id, "failed")

            except Exception:
                logger.exception(
                    "Could not persist email failure for job %s.",
                    job_id,
                )
                raise

            return False

        # Research jobs can be retried.
        if job.attempts < MAX_ATTEMPTS:
            await update_workflow(
                session_id=job.session_id,
                status="queued",
                error_message=str(exc),
            )

            await retry_job(job_id)

            return True

        await update_workflow(
            session_id=job.session_id,
            status="failed",
            error_message=str(exc),
            assistant_message=(
                "The research workflow failed after multiple attempts. "
                "Please try again."
            ),
        )

        await finish_job(job_id, "failed")

        return False



async def process_sqs_event(event: dict) -> dict:
    batch_item_failures = []

    records = event.get("Records", [])

    for record in records:
        message_id = record.get("messageId")

        try:
            body = json.loads(record["body"])

            if not isinstance(body, dict):
                raise ValueError("SQS message body must be a JSON object.")

            if "job_id" not in body:
                raise ValueError("SQS message is missing job_id.")

            job_id = int(body["job_id"])

            if job_id <= 0:
                raise ValueError("job_id must be a positive integer.")

            should_retry = await process_record(job_id)

            if should_retry:
                batch_item_failures.append({
                    "itemIdentifier": message_id
                })

        except Exception:
            logger.exception(
                "Failed to process SQS message %s.",
                message_id,
            )

            batch_item_failures.append({
                "itemIdentifier": message_id
            })

    return {
        "batchItemFailures": batch_item_failures
    }



_worker_loop = asyncio.new_event_loop()
asyncio.set_event_loop(_worker_loop)


def lambda_handler(event, context):
    logger.info(
        "Worker received %s SQS messages.",
        len(event.get("Records", [])),
    )

    return _worker_loop.run_until_complete(
        process_sqs_event(event)
    )


