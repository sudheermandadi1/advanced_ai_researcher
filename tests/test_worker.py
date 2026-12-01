
import json
from unittest.mock import AsyncMock

import pytest

import backend.worker as worker


@pytest.mark.asyncio
async def test_empty_and_malformed_sqs_events(
    monkeypatch,
):

    result = await worker.process_sqs_event({
        "Records": []
    })

    assert result["batchItemFailures"] == []

    result = await worker.process_sqs_event({
        "Records": [
            {
                "messageId": "msg-1",
                "body": "{invalid-json",
            }
        ]
    })

    assert result["batchItemFailures"] == [
        {"itemIdentifier": "msg-1"}
    ]


@pytest.mark.asyncio
async def test_missing_job_id_returns_batch_failure():

    result = await worker.process_sqs_event({
        "Records": [
            {
                "messageId": "msg-2",
                "body": json.dumps({
                    "invalid": 123,
                }),
            }
        ]
    })

    assert result["batchItemFailures"] == [
        {"itemIdentifier": "msg-2"}
    ]


@pytest.mark.asyncio
async def test_durable_database_retry_acknowledges_sqs_message(
    monkeypatch,
):

    monkeypatch.setattr(
        worker,
        "process_record",
        AsyncMock(return_value=True),
    )

    result = await worker.process_sqs_event({
        "Records": [
            {
                "messageId": "msg-3",
                "body": json.dumps({
                    "job_id": 123,
                }),
            }
        ]
    })

    # Research retries are now persisted through job state + outbox.
    # Once that DB transition succeeds, the SQS message is acknowledged.
    assert result["batchItemFailures"] == []


@pytest.mark.asyncio
async def test_duplicate_worker_delivery_is_skipped(
    monkeypatch,
):

    monkeypatch.setattr(
        worker,
        "claim_job",
        AsyncMock(return_value=None),
    )

    result = await worker.process_record(123)

    assert result is False
