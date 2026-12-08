import asyncio
import json
import logging
import os
import uuid

from agents import Runner
from agents.extensions.memory import SQLAlchemySession

from backend.config import settings

from backend.research_manager import research_manager
from backend.schemas import WorkflowResult, ReportData


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


from backend.database import (
    claim_job,
    engine,
    finish_job,
    get_workflow,
    heartbeat_job,
    update_workflow_for_claim,
    transition_claimed_job,
    get_research_execution_progress,
)


def build_manager_input(
    job_type: str,
    payload: dict,
    workflow,
    job_id: int,
    worker_id: str,
    fencing_token: int,
):
    previous = workflow.workflow_json or {}

    if job_type == "email":
        recipient_email = payload.get("recipient_email")

        context = {
            "action": "email",
            "original_topic": workflow.original_topic,
            "previous_workflow": previous,
            "email_authorized": payload.get("email_authorized") is True,
            "authorized_email": recipient_email,
            "report_data": {
                "short_summary": previous.get("short_summary", ""),
                "markdown_report": previous.get("markdown_report", ""),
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
            "approved_searches": payload.get("approved_searches", []),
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
            approved = payload.get("approved_searches", [])

            if not approved:
                raise ValueError(
                    "No approved searches were provided."
                )

            user_input = json.dumps({
                "original_topic": workflow.original_topic,
                "approved_searches": approved,
            })

        else:
            raise ValueError(
                f"Unknown research action: {action}"
            )

    else:
        raise ValueError(
            f"Unsupported job type: {job_type}"
        )

    # These values are consumed by backend tools for durable checkpoints.
    # Keep them out of the Manager's natural-language prompt.
    context["_job_id"] = job_id
    context["_worker_id"] = worker_id
    context["_fencing_token"] = fencing_token

    prompt_context = {
        key: value
        for key, value in context.items()
        if not key.startswith("_")
    }

    prompt = f"""Execute the research workflow using the supplied action.

Action:
{context['action']}

Original topic:
{workflow.original_topic}

User input:
{user_input}

Trusted workflow context:
{json.dumps(prompt_context, ensure_ascii=False)}

Follow the instructions for this action.
Return the required structured WorkflowResult.
"""

    return prompt, context


class LeaseLost(Exception):
    pass


async def _heartbeat_loop(
    job_id: int,
    worker_id: str,
    token: int,
):
    interval = getattr(
        settings,
        "job_heartbeat_seconds",
        30,
    )

    while True:
        await asyncio.sleep(interval)

        if not await heartbeat_job(
            job_id,
            worker_id,
            token,
        ):
            raise LeaseLost(
                f"Lease ownership lost for job {job_id}"
            )



async def _renew_lease(
    job_id: int,
    worker_id: str,
    token: int,
):
    """
    Explicitly renew the job lease between major processing steps.
    """

    renewed = await heartbeat_job(
        job_id,
        worker_id,
        token,
    )

    if not renewed:
        raise LeaseLost(
            f"Job {job_id} lost its lease during preparation."
        )

    logger.info(
        "Heartbeat renewed for job %s (token=%s).",
        job_id,
        token,
    )


async def _run_with_heartbeat(
    job_id: int,
    worker_id: str,
    token: int,
    awaitable,
):
    task = asyncio.create_task(awaitable)

    heartbeat = asyncio.create_task(
        _heartbeat_loop(
            job_id,
            worker_id,
            token,
        )
    )

    done, _ = await asyncio.wait(
        {task, heartbeat},
        return_when=asyncio.FIRST_COMPLETED,
    )

    if heartbeat in done:
        error = heartbeat.exception()

        task.cancel()

        await asyncio.gather(
            task,
            return_exceptions=True,
        )

        if error:
            raise error

        raise LeaseLost(
            f"Heartbeat stopped for job {job_id}"
        )

    heartbeat.cancel()

    await asyncio.gather(
        heartbeat,
        return_exceptions=True,
    )

    return await task



def restore_search_progress(
    approved_searches: list[dict],
    saved_search_results: dict[int, dict],
) -> tuple[list[dict], list[int]]:

    recovered_results = []
    completed_ids = []

    for item in approved_searches:
        search_id = int(item["id"])

        if search_id in saved_search_results:
            recovered_results.append(
                saved_search_results[search_id]
            )
            completed_ids.append(search_id)

    return recovered_results, completed_ids




async def process_record(job_id: int) -> bool:
    """
    Returns True only when the SQS record must be retried
    due to an infrastructure or persistence error.
    """

    worker_id = (
        f"{os.getenv('AWS_LAMBDA_FUNCTION_NAME', 'local')}-"
        f"{uuid.uuid4().hex}"
    )

    job = await claim_job(
        job_id,
        worker_id,
    )

    if job is None:
        logger.info(
            "Job %s is not queued; duplicate delivery acknowledged.",
            job_id,
        )
        return False

    token = job.fencing_token

    try:
        workflow = await get_workflow(
            job.session_id
        )
        await _renew_lease(
                job_id,
                worker_id,
                token,
            )

        if workflow is None:
            await finish_job(
                job_id,
                "failed",
                worker_id,
                token,
            )
            return False

        payload = job.payload or {}

        if job.job_type == "email":
            if (
                payload.get("email_authorized") is not True
                or not payload.get("recipient_email")
            ):
                raise PermissionError(
                    "Explicit email authorization and recipient are required."
                )

            previous = workflow.workflow_json or {}

            if (
                workflow.status != "queued"
                or previous.get("status") != "awaiting_email"
            ):
                raise ValueError(
                    "Workflow is not in the authorized email-delivery state."
                )

            if (
                not previous.get("markdown_report")
                or not previous.get("short_summary")
            ):
                raise ValueError(
                    "Research report or summary is missing."
                )

        elif job.job_type != "research":
            raise ValueError(
                f"Unsupported job type: {job.job_type}"
            )

        # --------------------------------------------------
        # STEP 1: Inspect previous research execution
        # --------------------------------------------------

        progress = None

        if (
            job.job_type == "research"
            and payload.get("action") == "selection"
        ):
            progress = await get_research_execution_progress(
                job_id
            )


            await _renew_lease(
                job_id,
                worker_id,
                token,
            )

        # --------------------------------------------------
        # STEP 2: Check whether final report already exists
        # --------------------------------------------------

        if progress is not None:

            saved_report = progress["final_report"]

            if saved_report is not None:

                approved_searches = payload.get(
                    "approved_searches",
                    [],
                )

                expected_report_input = {
                    "original_topic": workflow.original_topic,
                    "approved_search_ids": sorted(
                        int(item["id"])
                        for item in approved_searches
                    ),
                }

                # Confirm that this report belongs to this
                # exact research topic and approved search set.
                if (
                    progress["final_report_input"]
                    != expected_report_input
                ):
                    raise ValueError(
                        "Saved report does not match the current "
                        "research topic or approved searches."
                    )

                report = ReportData.model_validate(
                    saved_report
                )

                if (
                    not report.short_summary.strip()
                    or not report.markdown_report.strip()
                ):
                    raise ValueError(
                        "Saved final report is incomplete."
                    )

                logger.info(
                    "Job %s already has a completed report. "
                    "Skipping Research Manager and Writer Agent.",
                    job_id,
                )

                final = WorkflowResult(
                    status="awaiting_email",
                    short_summary=report.short_summary,
                    markdown_report=report.markdown_report,
                    follow_up_questions=report.follow_up_questions,
                    email_status="not_requested",
                    message=(
                        "Research report recovered from the "
                        "previous execution."
                    ),
                )

                # Persist the report into the normal workflow
                # and mark the research job completed atomically.
                saved = await transition_claimed_job(
                    job_id,
                    job.session_id,
                    worker_id,
                    token,
                    "completed",
                    final.status,
                    workflow_json=final.model_dump(mode="json"),
                    error_message=None,
                    assistant_message=final.message,
                )

                if not saved:
                    raise LeaseLost(
                        f"Job {job_id} lost its lease "
                        "during report recovery."
                    )

                return False

        # --------------------------------------------------
        # STEP 3: Build normal Manager input
        # --------------------------------------------------

        prompt, context = build_manager_input(
            job.job_type,
            payload,
            workflow,
            job_id=job_id,
            worker_id=worker_id,
            fencing_token=token,
        )

        await _renew_lease(
                job_id,
                worker_id,
                token,
            )

        # --------------------------------------------------
        # STEP 4: Restore completed searches into context
        # --------------------------------------------------

        if progress is not None:

            approved_searches = payload.get(
                "approved_searches",
                [],
            )

            recovered_results, completed_ids = (
                restore_search_progress(
                    approved_searches,
                    progress["search_results"],
                )
            )

            context["search_results"] = recovered_results
            context["completed_search_ids"] = completed_ids

            missing_ids = sorted(
                {
                    int(item["id"])
                    for item in approved_searches
                }
                - set(completed_ids)
            )

            logger.info(
                "Job %s recovery: completed searches=%s, "
                "remaining searches=%s.",
                job_id,
                completed_ids,
                missing_ids,
            )

            recovery_information = {
                "completed_search_ids": completed_ids,
                "completed_search_results": recovered_results,
                "remaining_search_ids": missing_ids,
            }

            # Include recovered results in the actual Manager prompt.
            prompt += (
                "\n\n"
                "RECOVERY MODE:\n"
                "This job was previously interrupted. "
                "The following searches have already completed. "
                "Their full results are provided below.\n\n"
                "Do not execute completed searches again. "
                "Execute only the remaining approved searches. "
                "After all approved results are available, "
                "generate the final report.\n\n"
                "RECOVERED EXECUTION DATA:\n"
                + json.dumps(
                    recovery_information,
                    ensure_ascii=False,
                )
            )

            await _renew_lease(
            job_id,
            worker_id,
            token,
        )

        changed = await update_workflow_for_claim(
            job_id,
            job.session_id,
            worker_id,
            token,
            "running",
        )

        await _renew_lease(
                job_id,
                worker_id,
                token,
            )

        

        if not changed:
            raise LeaseLost(
                f"Job {job_id} lost its lease before execution."
            )

        session = SQLAlchemySession(
            session_id=job.session_id,
            engine=engine,
            create_tables=True,
        )

        result = await _run_with_heartbeat(
            job_id,
            worker_id,
            token,
            Runner.run(
                research_manager,
                prompt,
                context=context,
                session=session,
                max_turns=settings.max_agent_turns,
            ),
        )

        if result.final_output is None:
            raise ValueError(
                "Research Manager returned no output."
            )

        final = WorkflowResult.model_validate(
            result.final_output
        )

        if final.status == "failed":
            raise RuntimeError(
                final.message or "Research workflow failed."
            )

        if job.job_type == "email":
            if (
                final.status != "completed"
                or final.email_status != "sent"
            ):
                raise RuntimeError(
                    "Email delivery was not confirmed by the Email Agent."
                )

        saved = await transition_claimed_job(
            job_id,
            job.session_id,
            worker_id,
            token,
            "completed",
            final.status,
            workflow_json=final.model_dump(mode="json"),
            error_message=None,
            assistant_message=(
                final.message
                or final.short_summary
                or final.status
            ),
        )

        if not saved:
            raise LeaseLost(
                f"Job {job_id} lost its lease before result persistence."
            )

        return False

    except LeaseLost:
        logger.warning(
            "Stopping stale worker for job %s (fencing token %s).",
            job_id,
            token,
        )
        return False

    except Exception as exc:
        logger.exception(
            "Job %s failed.",
            job_id,
        )

        if job.job_type == "email":
            await transition_claimed_job(
                job_id,
                job.session_id,
                worker_id,
                token,
                "failed",
                "failed",
                error_message=str(exc),
                assistant_message=(
                    "Email delivery could not be confirmed. "
                    "Please check the recipient inbox before "
                    "requesting another delivery."
                ),
            )
            return False

        if job.attempts < getattr(
            settings,
            "max_job_attempts",
            3,
        ):
            # Workflow reset, job requeue and outbox insertion
            # are performed in one transaction.
            await transition_claimed_job(
                job_id,
                job.session_id,
                worker_id,
                token,
                "queued",
                "queued",
                error_message=str(exc),
                enqueue_again=True,
            )
            return False

        await transition_claimed_job(
            job_id,
            job.session_id,
            worker_id,
            token,
            "failed",
            "failed",
            error_message=str(exc),
            assistant_message=(
                "The research workflow failed after multiple "
                "attempts. Please try again."
            ),
        )

        return False


async def process_sqs_event(event: dict) -> dict:
    failures = []

    for record in event.get("Records", []):
        message_id = record.get("messageId")

        try:
            body = json.loads(
                record["body"]
            )

            if (
                not isinstance(body, dict)
                or "job_id" not in body
            ):
                raise ValueError(
                    "SQS message must contain job_id."
                )

            job_id = int(body["job_id"])

            if job_id <= 0:
                raise ValueError(
                    "job_id must be positive."
                )

            await process_record(job_id)

        except Exception:
            logger.exception(
                "Unable to process SQS message %s.",
                message_id,
            )

            failures.append({
                "itemIdentifier": message_id
            })

    return {
        "batchItemFailures": failures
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