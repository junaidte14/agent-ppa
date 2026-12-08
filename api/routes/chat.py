
import logging
from uuid import UUID

from api.dependencies.auth import get_current_user
from fastapi import APIRouter, Depends, HTTPException
from llm_interface import LLMRateLimitError

from api.dependencies.chat import (
    get_agent_execution_service,
)
from api.schemas.chat import ChatRequest, ChatResponse

from services.agent_execution_service import (
    AgentExecutionService,
    AgentExecutionError,
    AgentTurnNotFoundError,
)
from services.agent_turn_service import (
    ActiveAgentTurnError,
    InvalidAgentTurnStateError,
)
from services.conversation_service import (
    conversation_service,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api",
    tags=["Chat"],
    dependencies=[Depends(get_current_user)],
)


@router.post(
    "/chat",
    response_model=ChatResponse,
)
def chat(
    request: ChatRequest,
    current_user: dict = Depends(get_current_user),
    execution_service: AgentExecutionService = Depends(
        get_agent_execution_service
    ),
):
    # Create a conversation when the frontend does not supply one.
    if request.conversation_id is None:
        try:
            conversation = conversation_service.create_conversation(user_id=current_user["id"])

            conversation_id = UUID(
                conversation["id"]
            )

        except Exception as error:
            logger.exception("Could not create conversation.")

            raise HTTPException(
                status_code=500,
                detail="Could not create a conversation.",
            ) from error

    else:
        conversation_id = request.conversation_id

    # Load the conversation and its existing history.
    try:
        conversation = conversation_service.get_conversation(
            user_id=current_user["id"],
            conversation_id=conversation_id,
        )

    except Exception as error:
        logger.exception(
            "Could not load conversation %s",
            conversation_id,
        )

        raise HTTPException(
            status_code=500,
            detail="Could not load the conversation.",
        ) from error

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    prior_messages = [
        message["message_data"]
        for message in conversation["messages"]
    ]

    # The execution service creates the agent turn and persists
    # the new user message and subsequent checkpoints.
    try:
        result = execution_service.start_turn(
            conversation_id=conversation_id,
            user_message=request.message,
            prior_messages=prior_messages,
        )

    except ActiveAgentTurnError as error:
        raise HTTPException(
            status_code=409,
            detail=(
                "This conversation already has an active agent turn. "
                "Resolve its pending operation before sending another message."
            ),
        ) from error

    except (AgentExecutionError, AgentTurnNotFoundError) as error:
        logger.exception(
            "Agent execution failed for conversation %s",
            conversation_id,
        )

        raise HTTPException(
            status_code=502,
            detail="The assistant could not complete your request.",
        ) from error

    except InvalidAgentTurnStateError as error:
        raise HTTPException(
            status_code=409,
            detail="The agent turn is in an invalid state.",
        ) from error

    except LLMRateLimitError as error:
        logger.warning(
            "LLM provider rate limit reached for conversation %s: %s",
            conversation_id,
            error,
        )

        detail = {
            "message": (
                "The AI provider is temporarily rate-limiting requests. "
                "The agent turn has been preserved for recovery."
            ),
            "turn_id": str(error.turn_id),
            "conversation_id": str(conversation_id),
        }

        headers = {}

        if error.retry_after_seconds is not None:
            headers["Retry-After"] = str(
                max(1, int(error.retry_after_seconds))
            )

        raise HTTPException(
            status_code=429,
            detail=detail,
            headers=headers or None,
        ) from error

    except Exception as error:
        logger.exception(
            "Unexpected error during agent execution for %s",
            conversation_id,
        )

        raise HTTPException(
            status_code=502,
            detail="The assistant could not complete your request.",
        ) from error

    return ChatResponse(
        conversation_id=conversation_id,
        turn_id=UUID(result["turn_id"]),
        status=result["status"],
        reply=result.get("reply"),
        approval=result.get("approval"),
    )
