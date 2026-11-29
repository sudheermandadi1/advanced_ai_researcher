
import asyncio
import json
import logging

from backend.worker import process_record


logger = logging.getLogger()
logger.setLevel(logging.INFO)


def handler(event, context):
    records = event.get("Records", [])

    for record in records:
        body = json.loads(record["body"])
        job_id = int(body["job_id"])

        logger.info(
            "Received SQS message for job %s",
            job_id,
        )

        should_retry = asyncio.run(
            process_record(job_id)
        )

        if should_retry:
            raise RuntimeError(
                f"Research job {job_id} should be retried."
            )

    return {
        "statusCode": 200,
        "message": "SQS records processed.",
    }
