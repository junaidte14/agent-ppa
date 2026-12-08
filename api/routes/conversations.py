
import logging
from uuid import UUID

from api.dependencies.auth import get_current_user
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from llm_interface import LLMRateLimitError

from api.dependencies.chat import get_agent_execution_service
from api.dependencies.turn_locks import get_turn_lock

from api.schemas.conversations import (
    ConversationDetail,
    ConversationListResponse,
    ConversationRenameRequest,
    ConversationSummary,
    ConversationRecoveryResponse,
)

from services.agent_execution_service import (
    AgentExecutionService,
    AgentExecutionError,
)

from services.agent_turn_service import (
    AgentTurnNotFoundError,
    InvalidAgentTurnStateError,
)

from services.conversation_service import conversation_service


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/conversations",
    tags=["Conversations"],
    dependencies=[Depends(get_current_user)],
)

def _recovery_response(
    conversation_id: UUID,
    turn_id: UUID,
    result: dict,
) -> ConversationRecoveryResponse:
    result_status = result.get("status")

    if result_status == "completed":
        return ConversationRecoveryResponse(
            conversation_id=conversation_id,
            turn_id=turn_id,
            status="completed",
            reply=result.get("reply") or "",
        )

    if result_status == "approval_required":
        approval = result.get("approval")

        if approval is None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Recovery returned an invalid approval state.",
            )

        return ConversationRecoveryResponse(
            conversation_id=conversation_id,
            turn_id=turn_id,
            status="approval_required",
            approval=approval,
        )

    if result_status == "waiting_for_retry":
        return ConversationRecoveryResponse(
            conversation_id=conversation_id,
            turn_id=turn_id,
            status="waiting_for_retry",
            retry_after_at=result.get("retry_after_at"),
        )

    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Recovery returned an unsupported agent-turn state.",
    )

@router.get(
    "",
    response_model=ConversationListResponse,
)
def list_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(get_current_user),
):
    try:
        return conversation_service.list_conversations(
            user_id=current_user["id"],
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetail,
)
def get_conversation(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
):
    conversation = conversation_service.get_conversation(
        user_id=current_user["id"],
        conversation_id=conversation_id,
    )

    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    return conversation


@router.post(
    "/{conversation_id}/recover",
    response_model=ConversationRecoveryResponse,
)
def recover_conversation(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
    execution_service: AgentExecutionService = Depends(
        get_agent_execution_service
    ),
):
    """
    Recover an interrupted agent turn belonging to a conversation.

    Recovery may resume tool execution or make another LLM request.
    The same process-local turn lock used by approval routes prevents
    concurrent resumption within this API process.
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

    turn_service = execution_service.turn_service

    turn = turn_service.get_active_turn(
        user_id=current_user["id"], conversation_id=conversation_id
    )

    if turn is None:
        return ConversationRecoveryResponse(
            conversation_id=conversation_id,
            status="no_active_turn",
        )

    turn_id = UUID(turn["id"])

    with get_turn_lock(turn_id):
        # Recheck after acquiring the lock. Another request may have
        # completed or otherwise changed the turn while we waited.
        turn = turn_service.get_active_turn(
            user_id=current_user["id"], conversation_id=conversation_id
        )

        if turn is None:
            return ConversationRecoveryResponse(
                conversation_id=conversation_id,
                status="no_active_turn",
            )

        current_turn_id = UUID(turn["id"])

        if current_turn_id != turn_id:
            # A different active turn appeared. Do not recover it
            # while holding a lock for the previous turn.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The active agent turn changed during recovery. "
                    "Retry the request."
                ),
            )

        try:
            result = execution_service.recover_turn(
                current_turn_id
            )

            # The recovery result may contain only the turn status.
            # Read the persisted deadline from PostgreSQL instead.
            if result.get("status") == "waiting_for_retry":
                latest_turn = turn_service.get_turn(user_id=current_user["id"], turn_id=current_turn_id)

                if latest_turn is None:
                    raise AgentTurnNotFoundError(
                        "The agent turn disappeared during recovery."
                    )

                result = {
                    **result,
                    "retry_after_at": latest_turn.get("retry_after_at"),
                }

        except LLMRateLimitError as error:
            logger.warning(
                "LLM rate limit while recovering conversation %s, turn %s: %s",
                conversation_id,
                current_turn_id,
                error,
            )

            headers = {}

            if error.retry_after_seconds is not None:
                headers["Retry-After"] = str(
                    max(1, int(error.retry_after_seconds))
                )

            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "The agent turn is preserved, but recovery was "
                    "interrupted by an LLM rate limit. Retry recovery."
                ),
                headers=headers or None,
            ) from error

        except (
            AgentExecutionError,
            AgentTurnNotFoundError,
            InvalidAgentTurnStateError,
        ) as error:
            logger.exception(
                "Could not recover conversation %s, turn %s",
                conversation_id,
                current_turn_id,
            )

            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    "The agent turn could not be recovered. "
                    "Its persisted state has been preserved."
                ),
            ) from error

        except Exception as error:
            logger.exception(
                "Unexpected error recovering conversation %s, turn %s",
                conversation_id,
                current_turn_id,
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="An unexpected error occurred during recovery.",
            ) from error

    return _recovery_response(
        conversation_id=conversation_id,
        turn_id=current_turn_id,
        result=result,
    )

@router.post(
    "/{conversation_id}/retry",
    response_model=ConversationRecoveryResponse,
)
def retry_conversation(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
    execution_service: AgentExecutionService = Depends(
        get_agent_execution_service
    ),
):
    """
    Explicitly retry an agent turn waiting after an LLM rate limit.

    Unlike conversation recovery, this endpoint is allowed to resume
    LLM execution. It is only called following an explicit user action.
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

    turn_service = execution_service.turn_service

    turn = turn_service.get_active_turn(
        user_id=current_user["id"], conversation_id=conversation_id
    )

    if turn is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is no active agent turn to retry.",
        )

    turn_id = UUID(turn["id"])

    with get_turn_lock(turn_id):
        # Re-read under the lock to avoid retrying stale state.
        turn = turn_service.get_active_turn(
            user_id=current_user["id"], conversation_id=conversation_id
        )

        if turn is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="There is no active agent turn to retry.",
            )

        current_turn_id = UUID(turn["id"])

        if current_turn_id != turn_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The active agent turn changed during the retry "
                    "request. Refresh the conversation and try again."
                ),
            )

        if turn["status"] != "waiting_for_retry":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The agent turn is not currently waiting for retry."
                ),
            )

        try:
            result = execution_service.retry_turn(
                current_turn_id
            )

        except LLMRateLimitError as error:
            logger.warning(
                "LLM rate limit while retrying conversation %s, "
                "turn %s: %s",
                conversation_id,
                current_turn_id,
                error,
            )

            headers = {}

            if error.retry_after_seconds is not None:
                headers["Retry-After"] = str(
                    max(1, int(error.retry_after_seconds))
                )

            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "The agent is still rate-limited. "
                    "Its retry state has been preserved."
                ),
                headers=headers or None,
            ) from error

        except InvalidAgentTurnStateError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(error),
            ) from error

        except (
            AgentExecutionError,
            AgentTurnNotFoundError,
        ) as error:
            logger.exception(
                "Could not retry conversation %s, turn %s",
                conversation_id,
                current_turn_id,
            )

            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    "The agent turn could not be retried. "
                    "Its persisted state has been preserved."
                ),
            ) from error

        except Exception as error:
            logger.exception(
                "Unexpected error retrying conversation %s, turn %s",
                conversation_id,
                current_turn_id,
            )

            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="An unexpected error occurred during retry.",
            ) from error

    return _recovery_response(
        conversation_id=conversation_id,
        turn_id=current_turn_id,
        result=result,
    )

@router.patch(
    "/{conversation_id}",
    response_model=ConversationSummary,
)
def rename_conversation(
    conversation_id: UUID,
    request: ConversationRenameRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        conversation = conversation_service.rename_conversation(
            user_id=current_user["id"],
            conversation_id=conversation_id,
            title=request.title,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    return conversation


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_conversation(
    conversation_id: UUID,
    current_user: dict = Depends(get_current_user),
):
    deleted = conversation_service.delete_conversation(
        user_id=current_user["id"],
        conversation_id=conversation_id,
    )

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)
