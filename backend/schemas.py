
from typing import Literal

from pydantic import (
    BaseModel,
    EmailStr,
    Field,
    field_validator,
)


WorkflowStatus = Literal[
    "queued",
    "running",
    "needs_clarification",
    "awaiting_selection",
    "awaiting_email",
    "completed",
    "failed",
]


class WebSearchItem(BaseModel):
    id: int
    query: str
    reason: str


class SearchResult(BaseModel):
    search_id: int
    query: str
    summary: str
    source_urls: list[str] = Field(default_factory=list)


class PlannerDecision(BaseModel):
    status: Literal[
        "needs_clarification",
        "awaiting_selection",
        "ready",
    ]

    clarifying_questions: list[str] = Field(default_factory=list)
    proposed_searches: list[WebSearchItem] = Field(default_factory=list)
    approved_searches: list[WebSearchItem] = Field(default_factory=list)
    message: str = ""


from pydantic import BaseModel, Field


class ReportData(BaseModel):
    short_summary: str = Field(
        ...,
        description="A concise summary of the research report.",
    )

    markdown_report: str = Field(
        ...,
        description="The complete research report in Markdown format.",
    )

    follow_up_questions: list[str] = Field(
        default_factory=list,
        description="Optional follow-up questions related to the research.",
    )
class WorkflowResult(BaseModel):
    status: WorkflowStatus = "running"
    clarifying_questions: list[str] = Field(default_factory=list)
    proposed_searches: list[WebSearchItem] = Field(default_factory=list)
    short_summary: str = ""
    markdown_report: str = ""
    follow_up_questions: list[str] = Field(default_factory=list)
    email_status: str = "not_requested"
    message: str = ""


class ResearchRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=128)
    user_input: str = Field(min_length=3, max_length=10000)


class MessageRequest(BaseModel):
    user_input: str = Field(min_length=1, max_length=10000)


class ClarificationRequest(BaseModel):
    answers: list[str] = Field(min_length=1, max_length=20)
    idempotency_key: str = Field(min_length=16, max_length=128)

    @field_validator("answers")
    @classmethod
    def validate_answers(cls, values):
        if any(not answer.strip() for answer in values):
            raise ValueError(
                "Clarification answers cannot be empty."
            )

        return [answer.strip() for answer in values]

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Idempotency key cannot be empty.")

        return value


class SearchSelectionRequest(BaseModel):
    selected_search_ids: list[int] = Field(
        min_length=1,
        max_length=50,
    )

    idempotency_key: str = Field(
        min_length=16,
        max_length=128,
    )

    @field_validator("selected_search_ids")
    @classmethod
    def validate_search_ids(cls, values):
        if any(value <= 0 for value in values):
            raise ValueError("Search IDs must be positive.")

        if len(values) != len(set(values)):
            raise ValueError(
                "Duplicate search IDs are not allowed."
            )

        return values

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Idempotency key cannot be empty.")

        return value


class EmailRequest(BaseModel):
    recipient_email: EmailStr
    confirm_send: bool = False
    idempotency_key: str = Field(
        min_length=16,
        max_length=128,
    )

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Idempotency key cannot be empty.")

        return value


class ResearchResponse(BaseModel):
    session_id: str
    original_topic: str
    status: str
    message: str


class WorkflowStatusResponse(BaseModel):
    session_id: str
    original_topic: str
    status: str
    workflow: WorkflowResult | None = None
    error_message: str | None = None


class ChatMessageResponse(BaseModel):
    role: str
    content: str
    created_at: str


class ChatHistoryResponse(BaseModel):
    session_id: str
    messages: list[ChatMessageResponse]
