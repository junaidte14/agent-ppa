from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class AgentEventResponse(BaseModel):
    id: UUID
    event_id: UUID

    agent_turn_id: UUID | None = None
    conversation_id: UUID | None = None

    event_type: str
    event_status: str | None = None

    tool_name: str | None = None
    tool_call_id: str | None = None

    event_data: dict[str, Any] = Field(default_factory=dict)

    duration_ms: int | None = None
    created_at: datetime


class ActivityListResponse(BaseModel):
    events: list[AgentEventResponse]
    total: int
    limit: int
    offset: int