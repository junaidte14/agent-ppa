from uuid import UUID

from api.dependencies.auth import get_current_user
from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.dependencies.chat import get_agent_execution_service
from api.schemas.activity import ActivityListResponse

from services.agent_event_service import agent_event_service
from services.agent_execution_service import AgentExecutionService

from services.conversation_service import conversation_service


router = APIRouter(
    prefix="/api",
    tags=["Activity"],
    dependencies=[Depends(get_current_user)],
)


@router.get(
    "/activity",
    response_model=ActivityListResponse,
)
def list_recent_activity(
    current_user: dict = Depends(get_current_user),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """
    Retrieve the latest agent execution events.

    Events are ordered newest first.
    """

    return agent_event_service.list_recent_events(
        user_id=current_user["id"],
        limit=limit,
        offset=offset,
    )


@router.get(
    "/conversations/{conversation_id}/activity",
    response_model=ActivityListResponse,
)
def list_conversation_activity(
    conversation_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(get_current_user),
):
    """
    Retrieve chronological execution events for one conversation.
    """

    conversation = conversation_service.get_conversation(
        user_id=current_user["id"],
        conversation_id=conversation_id,
    )

    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    return agent_event_service.list_conversation_events(
        user_id=current_user["id"],
        conversation_id=conversation_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/agent-turns/{turn_id}/activity",
    response_model=ActivityListResponse,
)
def list_agent_turn_activity(
    turn_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(get_current_user),
    execution_service: AgentExecutionService = Depends(
        get_agent_execution_service
    ),
):
    """
    Retrieve chronological execution events for one agent turn.
    """

    turn = execution_service.turn_service.get_turn(user_id=current_user["id"], turn_id=turn_id)

    if turn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent turn not found.",
        )

    return agent_event_service.list_turn_events(
        user_id=current_user["id"],
        agent_turn_id=turn_id,
        limit=limit,
        offset=offset,
    )
