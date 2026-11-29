
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

import backend.main as main


client = TestClient(main.app)


def test_health_endpoint():

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_research_submission(monkeypatch):

    monkeypatch.setattr(
        main,
        "get_workflow",
        AsyncMock(return_value=None),
    )

    monkeypatch.setattr(
        main,
        "create_workflow_and_job",
        AsyncMock(return_value=101),
    )

    publish = AsyncMock()

    monkeypatch.setattr(
        main,
        "publish_job",
        publish,
    )

    response = client.post(
        "/research",
        json={
            "session_id": "api-test-1",
            "user_input": "Research AI agents",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    publish.assert_awaited_once_with(101)


def test_duplicate_research_session(monkeypatch):

    monkeypatch.setattr(
        main,
        "get_workflow",
        AsyncMock(
            return_value=SimpleNamespace(
                session_id="api-test-2",
            )
        ),
    )

    response = client.post(
        "/research",
        json={
            "session_id": "api-test-2",
            "user_input": "Research RAG",
        },
    )

    assert response.status_code == 409


def test_missing_workflow_returns_404(monkeypatch):

    monkeypatch.setattr(
        main,
        "get_workflow",
        AsyncMock(return_value=None),
    )

    response = client.get(
        "/workflow/unknown-session"
    )

    assert response.status_code == 404


def test_clarification_and_selection_endpoints(
    monkeypatch,
):

    workflow = SimpleNamespace(
        workflow_json={
            "clarifying_questions": [
                "Which models should be compared?"
            ]
        }
    )

    monkeypatch.setattr(
        main,
        "get_workflow",
        AsyncMock(return_value=workflow),
    )

    create_job = AsyncMock(return_value=200)
    publish = AsyncMock()

    monkeypatch.setattr(
        main,
        "create_action_job",
        create_job,
    )

    monkeypatch.setattr(
        main,
        "publish_job",
        publish,
    )

    clarification = client.post(
        "/workflow/api-test-3/clarification",
        json={
            "answers": ["GPT and Claude"],
            "idempotency_key": "clarification-test-001"
        },
    )

    selection = client.post(
        "/workflow/api-test-3/selection",
        json={
            "selected_search_ids": [1, 2],
           "idempotency_key": "selection-test-001",
        },
    )

    assert clarification.status_code == 200
    assert selection.status_code == 200

    assert create_job.await_count == 2
    assert publish.await_count == 2


def test_email_requires_explicit_confirmation():

    response = client.post(
        "/workflow/api-test-4/email",
        json={
            "recipient_email": "test@example.com",
            "confirm_send": False,
            "idempotency_key": "email-confirm-test-001"
        },
    )

    assert response.status_code == 400


def test_email_submission(monkeypatch):

    monkeypatch.setattr(
        main,
        "create_email_job",
        AsyncMock(return_value=300),
    )

    publish = AsyncMock()

    monkeypatch.setattr(
        main,
        "publish_job",
        publish,
    )

    response = client.post(
        "/workflow/api-test-5/email",
        json={
            "recipient_email": "test@example.com",
            "confirm_send": True,
           "idempotency_key": "email-submit-test-001"
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "queued"

    publish.assert_awaited_once_with(300)
