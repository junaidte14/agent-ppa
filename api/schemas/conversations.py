
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from api.schemas.chat import ApprovalResponse


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationMessageResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    agent_turn_id: UUID | None = None
    message_order: int
    role: str
    content: str | None
    message_data: dict[str, Any]
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[ConversationMessageResponse]


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Conversation title cannot be empty.")

        return value


class ConversationListResponse(BaseModel):
    items: list[ConversationSummary]
    total: int
    limit: int
    offset: int


class ConversationRecoveryResponse(BaseModel):
    conversation_id: UUID
    turn_id: UUID | None = None

    status: Literal[
        "no_active_turn",
        "completed",
        "approval_required",
        "waiting_for_retry",
    ]

    reply: str | None = None
    approval: ApprovalResponse | None = None
    retry_after_at: datetime | None = None
