
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, ConfigDict


class ChatRequest(BaseModel):
    message: str = Field(
        min_length=1,
        max_length=4000,
    )

    conversation_id: UUID | None = None

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Message cannot be empty.")

        return value


class ApprovalResponse(BaseModel):
    id: UUID
    agent_turn_id: UUID
    idempotency_key: str
    tool_name: str
    arguments: dict[str, Any]
    decision: Literal["pending", "approved", "rejected"]
    created_at: datetime
    decided_at: datetime | None = None


class ChatResponse(BaseModel):
    conversation_id: UUID
    turn_id: UUID
    status: Literal["completed", "approval_required"]
    reply: str | None = None
    approval: ApprovalResponse | None = None


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected"]

class ApprovalDecisionResponse(BaseModel):
    approval: ApprovalResponse
    turn_id: UUID
    status: Literal["completed", "approval_required"]
    reply: str | None = None
    next_approval: ApprovalResponse | None = None
