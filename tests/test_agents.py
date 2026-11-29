
from types import SimpleNamespace

import pytest

from backend.research_manager import research_manager
from backend.planner_agent import planner_agent
from backend.search_agent import search_agent
from backend.writer_agent import writer_agent
from backend.email_agent import email_agent

from backend.worker import build_manager_input


def test_agent_registration():

    agents = [
        research_manager,
        planner_agent,
        search_agent,
        writer_agent,
        email_agent,
    ]

    assert len(agents) == 5

    assert len({
        agent.name for agent in agents
    }) == 5

    assert len(research_manager.tools) >= 5


def test_initial_research_input():

    workflow = SimpleNamespace(
        original_topic="Research AI agents",
        workflow_json={},
    )

    prompt, context = build_manager_input(
        "research",
        {
            "action": "initial",
            "user_input": "Research AI agents",
        },
        workflow,
    )

    assert "Research AI agents" in prompt
    assert context["action"] == "initial"
    assert context["email_authorized"] is False


def test_clarification_input():

    workflow = SimpleNamespace(
        original_topic="Research RAG",
        workflow_json={
            "clarifying_questions": [
                "Which vector database?",
            ]
        },
    )

    prompt, context = build_manager_input(
        "research",
        {
            "action": "clarification",
            "answers": ["ChromaDB"],
        },
        workflow,
    )

    assert "ChromaDB" in prompt
    assert context["clarification_answers"] == ["ChromaDB"]


def test_approved_selection_input():

    workflow = SimpleNamespace(
        original_topic="Research AI agents",
        workflow_json={},
    )

    approved = [
        {
            "id": 1,
            "query": "AI agent architecture",
            "reason": "Understand architecture",
        }
    ]

    prompt, context = build_manager_input(
        "research",
        {
            "action": "selection",
            "approved_searches": approved,
        },
        workflow,
    )

    assert context["approved_searches"] == approved
    assert "AI agent architecture" in prompt


def test_invalid_worker_action_rejected():

    workflow = SimpleNamespace(
        original_topic="Research AI",
        workflow_json={},
    )

    with pytest.raises(ValueError):
        build_manager_input(
            "research",
            {
                "action": "invalid_action",
            },
            workflow,
        )
