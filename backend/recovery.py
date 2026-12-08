
"""Scheduled recovery entry point: recover expired jobs and dispatch pending outbox events."""

import asyncio
import json
import logging

import boto3

from backend.config import settings
from backend.database import (
    claim_outbox_batch,
    mark_outbox_failed,
    mark_outbox_published,
    recover_expired_jobs,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


if not settings.sqs_queue_url:
    logger.warning("SQS_QUEUE_URL is not configured.")

sqs = boto3.client(
    "sqs",
    region_name=settings.aws_region,
)


async def dispatch_outbox_events():
    dispatched = 0
    errors = 0

    events = await claim_outbox_batch(limit=50)

    for event_id, payload in events:

        # Step 1: Send the message to SQS.
        try:
            response = await asyncio.to_thread(
                sqs.send_message,
                QueueUrl=settings.sqs_queue_url,
                MessageBody=json.dumps(payload),
            )

            if not response.get("MessageId"):
                raise RuntimeError(
                    "SQS did not return a MessageId."
                )

        except Exception as exc:
            logger.exception(
                "Failed to send outbox event %s to SQS.",
                event_id,
            )
  
            try:
                await mark_outbox_failed(
                    event_id,
                    str(exc),
                )
            except Exception:
                logger.exception(
                    "Could not update failed outbox event %s.",
                    event_id,
                )

            errors += 1
            continue

        # Step 2: SQS accepted the message.
        # Mark the corresponding outbox event as published.
        try:
            await mark_outbox_published(event_id)
            dispatched += 1

        except Exception:
            # SQS may already have accepted the message.
            # Do not immediately mark it failed and trigger another send.
            # Its lock will eventually expire if the database update failed.
            logger.exception(
                "SQS accepted event %s, but its published status "
                "could not be saved in the database.",
                event_id,
            )

    return {
        "dispatched": dispatched,
        "dispatch_errors": errors,
    }


async def run_recovery():

    if not settings.sqs_queue_url:
        raise RuntimeError(
            "SQS_QUEUE_URL is not configured for recovery dispatcher."
        )

    # Step 1: Find abandoned jobs and recover eligible research jobs.
    recovery_stats = await recover_expired_jobs()

    logger.info(
        "Expired-job recovery completed: %s",
        recovery_stats,
    )

    # Step 2: Dispatch pending outbox events to SQS.
    dispatch_stats = await dispatch_outbox_events()

    logger.info(
        "Outbox dispatch completed: %s",
        dispatch_stats,
    )

    return {
        **recovery_stats,
        **dispatch_stats,
    }


# Reuse one event loop across Lambda invocations.
_loop = asyncio.new_event_loop()
asyncio.set_event_loop(_loop)


def lambda_handler(event, context):
    return _loop.run_until_complete(run_recovery())
