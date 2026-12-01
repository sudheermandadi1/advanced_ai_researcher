"""Scheduled recovery entry point: expire abandoned leases and dispatch DB outbox."""
import asyncio
import json
import logging

import boto3

from backend.config import settings
from backend.database import (
    claim_outbox_batch, mark_outbox_failed, mark_outbox_published,
    recover_expired_jobs,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
sqs = boto3.client("sqs", region_name=settings.aws_region)


async def run_recovery():
    recovery_stats = await recover_expired_jobs()
    dispatched = 0
    errors = 0
    if not settings.sqs_queue_url:
        raise RuntimeError("SQS_QUEUE_URL is not configured for recovery dispatcher.")
    events = await claim_outbox_batch(limit=50)
    for event_id, payload in events:
        try:
            response = await asyncio.to_thread(
                sqs.send_message,
                QueueUrl=settings.sqs_queue_url,
                MessageBody=json.dumps(payload),
            )
            if not response.get("MessageId"):
                raise RuntimeError("SQS did not return MessageId.")
            await mark_outbox_published(event_id)
            dispatched += 1
        except Exception as exc:
            logger.exception("Outbox event %s dispatch failed.", event_id)
            await mark_outbox_failed(event_id, str(exc))
            errors += 1
    return {**recovery_stats, "dispatched": dispatched, "dispatch_errors": errors}


_loop = asyncio.new_event_loop()
asyncio.set_event_loop(_loop)

def lambda_handler(event, context):
    return _loop.run_until_complete(run_recovery())
