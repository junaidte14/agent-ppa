
import logging
from uuid import UUID
from api.dependencies.turn_locks import get_turn_lock
from api.dependencies.auth import get_current_user
from fastapi import APIRouter, Depends, HTTPException
from llm_interface import LLMRateLimitError
from api.dependencies.chat import get_agent_execution_service
from api.schemas.chat import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalResponse,
)

from services.agent_execution_service import (
    AgentExecutionService,
    AgentExecutionError,
)
from services.agent_turn_service import (
    AgentTurnNotFoundError,
    InvalidAgentTurnStateError,
)
from services.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    ApprovalAlreadyDecidedError,
    InvalidApprovalStateError,
    approval_service,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/approvals",
    tags=["Approvals"],
    dependencies=[Depends(get_current_user)],
)


def get_approval_service() -> ApprovalService:
    return approval_service

def _completed_result(
    turn: dict,
) -> dict:
    messages = turn["execution_state"].get("messages", [])

    reply = ""

    for message in reversed(messages):
        if (
            message.get("role") == "assistant"
            and not message.get("tool_calls")
        ):
            reply = message.get("content") or ""
            break

    return {
        "status": "completed",
        "turn_id": turn["id"],
        "reply": reply,
    }


def _resume_approval(
    user_id: UUID,
    approval_id: UUID,
    execution_service: AgentExecutionService,
    approval_service_instance: ApprovalService,
) -> dict:
    approval = approval_service_instance.get_approval(
        user_id=user_id, approval_id=approval_id
    )

    if approval is None:
        raise HTTPException(
            status_code=404,
            detail="Approval request not found.",
        )

    if approval["decision"] == "pending":
        raise HTTPException(
            status_code=409,
            detail="This approval request has not been decided.",
        )

    turn_id = UUID(approval["agent_turn_id"])

    with get_turn_lock(turn_id):
        turn = execution_service.turn_service.get_turn(user_id=user_id, turn_id=turn_id)

        if turn is None:
            raise HTTPException(
                status_code=404,
                detail="The associated agent turn was not found.",
            )

        # A retry after successful completion must not execute again.
        if turn["status"] == "completed":
            return _completed_result(turn)

        try:
            return execution_service.resume_after_approval(
                approval_id
            )

        except LLMRateLimitError as error:
            logger.warning(
                "LLM rate limit while resuming approval %s: %s",
                approval_id,
                error,
            )

            headers = {}

            if error.retry_after_seconds is not None:
                headers["Retry-After"] = str(
                    max(1, int(error.retry_after_seconds))
                )

            raise HTTPException(
                status_code=429,
                detail=(
                    "The approval decision was saved and the tool result "
                    "may already be checkpointed. The agent turn is "
                    "preserved. Retry the resume request."
                ),
                headers=headers or None,
            ) from error
        
        except (
            AgentExecutionError,
            AgentTurnNotFoundError,
            InvalidAgentTurnStateError,
        ) as error:
            logger.exception(
                "Could not resume approval %s",
                approval_id,
            )

            raise HTTPException(
                status_code=502,
                detail=(
                    "The decision was saved, but the assistant "
                    "could not resume execution. Retry the resume request."
                ),
            ) from error


@router.get(
    "/pending",
    response_model=list[ApprovalResponse],
)
def list_pending_approvals(
    current_user: dict = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
):
    try:
        return service.list_pending(user_id=current_user["id"])

    except Exception as error:
        logger.exception("Could not list pending approvals.")

        raise HTTPException(
            status_code=500,
            detail="Could not load pending approvals.",
        ) from error



@router.post(
    "/{approval_id}/decision",
    response_model=ApprovalDecisionResponse,
)
def decide_approval(
    approval_id: UUID,
    request: ApprovalDecisionRequest,
    current_user: dict = Depends(get_current_user),
    execution_service: AgentExecutionService = Depends(
        get_agent_execution_service
    ),
    approval_service_instance: ApprovalService = Depends(
        get_approval_service
    ),
):
    existing = approval_service_instance.get_approval(
        user_id=current_user["id"], approval_id=approval_id
    )

    if existing is None:
        raise HTTPException(
            status_code=404,
            detail="Approval request not found.",
        )

    turn_id = UUID(existing["agent_turn_id"])

    with get_turn_lock(turn_id):
        try:
            # Record the decision. Do not use this method's
            # return value as the approval response object.
            execution_service.decide_approval(
                approval_id=approval_id,
                decision=request.decision,
            )

        except ApprovalAlreadyDecidedError as error:
            # Permit retries of the same decision.
            current_approval = (
                approval_service_instance.get_approval(
                    user_id=current_user["id"], approval_id=approval_id
                )
            )

            if current_approval is None:
                raise HTTPException(
                    status_code=404,
                    detail="Approval request not found.",
                ) from error

            if current_approval["decision"] != request.decision:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This approval request has already received "
                        "a different decision."
                    ),
                ) from error

        except ApprovalNotFoundError as error:
            raise HTTPException(
                status_code=404,
                detail="Approval request not found.",
            ) from error

        except (
            InvalidApprovalStateError,
            InvalidAgentTurnStateError,
        ) as error:
            raise HTTPException(
                status_code=409,
                detail="The approval request cannot be decided.",
            ) from error

        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail=str(error),
            ) from error

        except Exception as error:
            logger.exception(
                "Could not save approval decision %s",
                approval_id,
            )

            raise HTTPException(
                status_code=500,
                detail="Could not save the approval decision.",
            ) from error

        # Always retrieve the canonical persisted approval record.
        approval = approval_service_instance.get_approval(
            user_id=current_user["id"], approval_id=approval_id
        )

        if approval is None:
            raise HTTPException(
                status_code=404,
                detail="Approval request not found.",
            )

        # The decision is committed before execution resumes.
        result = _resume_approval(
            user_id=current_user["id"],
            approval_id=approval_id,
            execution_service=execution_service,
            approval_service_instance=approval_service_instance,
        )

    return ApprovalDecisionResponse(
        approval=approval,
        turn_id=UUID(result["turn_id"]),
        status=result["status"],
        reply=result.get("reply"),
        next_approval=result.get("approval"),
    )


@router.post(
    "/{approval_id}/resume",
    response_model=ApprovalDecisionResponse,
)
def resume_approval(
    approval_id: UUID,
    current_user: dict = Depends(get_current_user),
    execution_service: AgentExecutionService = Depends(
        get_agent_execution_service
    ),
    approval_service_instance: ApprovalService = Depends(
        get_approval_service
    ),
):
    approval = approval_service_instance.get_approval(
        user_id=current_user["id"], approval_id=approval_id
    )

    if approval is None:
        raise HTTPException(
            status_code=404,
            detail="Approval request not found.",
        )

    result = _resume_approval(
        user_id=current_user["id"],
        approval_id=approval_id,
        execution_service=execution_service,
        approval_service_instance=approval_service_instance,
    )

    return ApprovalDecisionResponse(
        approval=approval,
        turn_id=UUID(result["turn_id"]),
        status=result["status"],
        reply=result.get("reply"),
        next_approval=result.get("approval"),
    )
