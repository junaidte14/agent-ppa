
import json
import hashlib
from typing import Any
from time import perf_counter
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL
from datetime import datetime, timedelta, timezone
import logging
from time import perf_counter

from database.tenant import get_current_user_id

from services.agent_event_service import (
    AgentEventService,
    agent_event_service,
)

from llm_interface import LLMClient, LLMRateLimitError
from prompts import SYSTEM_PROMPT

from tools.base import Tool
from tools.policy import DEFAULT_TOOL_POLICY, ToolPolicy
from tools.registry import TOOL_REGISTRY, TOOL_DEFINITIONS

from services.agent_turn_service import (
    AgentTurnService,
    AgentTurnNotFoundError,
    InvalidAgentTurnStateError,
    agent_turn_service,
)
from services.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    ApprovalAlreadyDecidedError,
    approval_service,
)
from services.conversation_service import (
    ConversationService,
    conversation_service,
)
from services.idempotency_service import (
    IdempotencyService,
    idempotency_service,
)


MAX_TOOL_ROUNDS = 5
LEASE_DURATION_SECONDS = 60
logger = logging.getLogger(__name__)


class AgentExecutionError(Exception):
    pass


class ToolExecutionUncertainError(AgentExecutionError):
    pass


class InvalidToolCallError(AgentExecutionError):
    pass


class AgentExecutionService:
    """
    Browser-oriented agent execution service.

    Responsibilities:
    - Persist agent turns and execution checkpoints.
    - Execute authorized tools.
    - Persist and resume human approval requests.
    - Preserve multi-tool execution state.
    - Recover interrupted execution.
    - Support durable, explicit retries after LLM rate limits.

    This service deliberately does not use the synchronous CLI
    approval callback or tools.registry.execute_tool().
    """

    def __init__(
        self,
        llm: LLMClient,
        turn_service: AgentTurnService = agent_turn_service,
        approval_service_instance: ApprovalService = approval_service,
        conversation_service_instance: ConversationService = conversation_service,
        idempotency_service_instance: IdempotencyService = idempotency_service,
        tool_registry: dict[str, Tool] | None = None,
        tool_definitions: list[dict[str, Any]] | None = None,
        policy: ToolPolicy = DEFAULT_TOOL_POLICY,
        system_prompt: str = SYSTEM_PROMPT,
        event_service_instance: AgentEventService = agent_event_service,
        user_id: UUID | None = None,
    ):
        self.user_id = user_id or get_current_user_id()
        self.llm = llm
        self.turn_service = turn_service
        self.approval_service = approval_service_instance
        self.conversation_service = conversation_service_instance
        self.idempotency_service = idempotency_service_instance

        self.tool_registry = tool_registry or TOOL_REGISTRY
        self.tool_definitions = (
            tool_definitions
            if tool_definitions is not None
            else TOOL_DEFINITIONS
        )

        self.policy = policy
        self.system_prompt = system_prompt
        self.event_service = event_service_instance

    @staticmethod
    def _approval_event_id(
        approval_id: str,
        event_type: str,
    ) -> UUID:
        return uuid5(
            NAMESPACE_URL,
            f"agent-ppa:approval:{approval_id}:{event_type}",
        )
    # ---------------------------------------------------------
    # State helpers
    # ---------------------------------------------------------
    @staticmethod
    def _initial_state() -> dict[str, Any]:
        return {
            "schema_version": 1,
            "messages": [],
            "round_number": 0,
            "tool_calls": [],
            "current_tool_index": 0,
            "pending_approval": None,
        }

    @staticmethod
    def _message_key(prefix: str, value: str) -> str:
        """
        Generate a deterministic, bounded message persistence key.

        Hashing avoids PostgreSQL's 255-character message-key limit
        when an external tool-call ID is unusually long.
        """
        digest = hashlib.sha256(
            value.encode("utf-8")
        ).hexdigest()

        return f"{prefix}:{digest}"

    @staticmethod
    def _normalize_json(value: Any) -> Any:
        try:
            return json.loads(
                json.dumps(value, allow_nan=False)
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Value must contain JSON-serializable data."
            ) from exc

    def _check_tool_pre_execution(
        self,
        tool: Tool,
        arguments: dict[str, Any],
    ) -> str | None:
        """
        Run an optional tool-specific pre-execution check.

        A failed check blocks execution. Exceptions fail closed.
        """
        checker = getattr(tool, "check_pre_execution", None)

        if checker is None:
            return None

        try:
            result = checker(arguments)

        except Exception:
            return (
                "Tool pre-execution check failed. "
                "The action was not performed."
            )

        if result is not None and not isinstance(result, str):
            return (
                "Tool pre-execution check returned an invalid result. "
                "The action was not performed."
            )

        return result

    @staticmethod
    def _tool_call_parts(
        tool_call: dict[str, Any],
    ) -> tuple[str, str, str]:
        if not isinstance(tool_call, dict):
            raise InvalidToolCallError(
                "Tool call must be a dictionary."
            )

        call_id = tool_call.get("id")
        function = tool_call.get("function")

        if not isinstance(call_id, str) or not call_id.strip():
            raise InvalidToolCallError(
                "Tool call must contain a valid ID."
            )

        if len(call_id) > 255:
            raise InvalidToolCallError(
                "Tool call ID cannot exceed 255 characters."
            )

        if not isinstance(function, dict):
            raise InvalidToolCallError(
                "Tool call must contain a function object."
            )

        tool_name = function.get("name")
        arguments_json = function.get("arguments")

        if not isinstance(tool_name, str) or not tool_name.strip():
            raise InvalidToolCallError(
                "Tool call must contain a valid function name."
            )

        if not isinstance(arguments_json, str):
            raise InvalidToolCallError(
                "Tool arguments must be a JSON string."
            )

        return call_id, tool_name, arguments_json

    def _save_state(
        self,
        turn_id: UUID,
        state: dict[str, Any],
    ) -> None:
        saved = self.turn_service.save_execution_state(
                user_id=self.user_id,
            turn_id=turn_id,
            execution_state=state,
        )

        if not saved:
            raise AgentExecutionError(
                "Could not persist agent execution state."
            )

    def _checkpoint(
        self,
        turn_id: UUID,
        state: dict[str, Any],
        messages_to_persist: list[dict[str, Any]],
        message_keys: list[str],
    ) -> None:
        if messages_to_persist:
            self.turn_service.save_checkpoint(
                user_id=self.user_id,
                turn_id=turn_id,
                messages=messages_to_persist,
                message_keys=message_keys,
                execution_state=state,
            )
        else:
            self._save_state(turn_id, state)

    def _append_context_message(
        self,
        state: dict[str, Any],
        message: dict[str, Any],
    ) -> None:
        state["messages"].append(
            self._normalize_json(message)
        )

    def _build_messages(
        self,
        state: dict[str, Any],
    ) -> list[dict[str, Any]]:
        return [
            {
                "role": "system",
                "content": self.system_prompt,
            },
            *state["messages"],
        ]

    def _record_event(
        self,
        turn_id: UUID,
        event_type: str,
        state: dict[str, Any] | None = None,
        event_status: str | None = None,
        tool_name: str | None = None,
        tool_call_id: str | None = None,
        event_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        event_id: UUID | None = None,
    ) -> None:
        """
        Best-effort Activity recording.

        Observability failures must never change agent execution behavior.
        """

        try:
            conversation_id = None

            if state is not None:
                conversation_id = state.get("conversation_id")

            if conversation_id is None:
                turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

                if turn is not None:
                    conversation_id = turn.get("conversation_id")

            self.event_service.record_event(
                user_id=self.user_id,
                event_id=event_id,
                agent_turn_id=turn_id,
                conversation_id=(
                    UUID(str(conversation_id))
                    if conversation_id is not None
                    else None
                ),
                event_type=event_type,
                event_status=event_status,
                tool_name=tool_name,
                tool_call_id=tool_call_id,
                event_data=event_data or {},
                duration_ms=duration_ms,
            )

        except Exception:
            logger.exception(
                "Failed to record agent event: %s (turn_id=%s)",
                event_type,
                turn_id,
            )

    # ---------------------------------------------------------
    # Turn creation
    # ---------------------------------------------------------

    def start_turn(
        self,
        conversation_id: UUID,
        user_message: str,
        prior_messages: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(user_message, str) or not user_message.strip():
            raise ValueError(
                "User message must be a non-empty string."
            )

        if prior_messages is None:
            prior_messages = []

        if not isinstance(prior_messages, list):
            raise ValueError(
                "Prior messages must be a list."
            )

        state = self._initial_state()
        state["conversation_id"] = str(conversation_id)

        for message in prior_messages:
            if not isinstance(message, dict):
                raise ValueError(
                    "Every prior message must be a dictionary."
                )

            if message.get("role") == "system":
                continue

            state["messages"].append(
                self._normalize_json(message)
            )

        user_message_data = {
            "role": "user",
            "content": user_message,
        }

        state["messages"].append(user_message_data)

        turn = self.turn_service.create_turn(
                user_id=self.user_id,
            conversation_id=conversation_id,
            execution_state=state,
        )

        turn_id = UUID(turn["id"])

        try:
            self._checkpoint(
                turn_id=turn_id,
                state=state,
                messages_to_persist=[user_message_data],
                message_keys=["user:first"],
            )

            self._record_event(
                turn_id=turn_id,
                event_type="turn_started",
                state=state,
                event_status="started",
            )

            return self._drive_turn(
                turn_id=turn_id,
                state=state,
            )

        except LLMRateLimitError as error:
            error.turn_id = str(turn_id)
            raise

        except Exception:
            current_turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

            if (
                current_turn is not None
                and current_turn["status"] == "running"
            ):
                self.turn_service.fail_turn(
                user_id=self.user_id, turn_id=turn_id)

            raise

    # ---------------------------------------------------------
    # LLM execution loop
    # ---------------------------------------------------------

    def _drive_turn(
        self,
        turn_id: UUID,
        state: dict[str, Any],
    ) -> dict[str, Any]:

        while state["round_number"] < MAX_TOOL_ROUNDS:

            pending = state.get("pending_approval")

            if pending is not None:
                return self._ensure_approval_request(
                    turn_id,
                    state,
                )

            request_started_at = perf_counter()
            self._record_event(
                turn_id=turn_id,
                event_type="llm_request_started",
                state=state,
                event_status="started",
                event_data={
                    "round_number": state["round_number"],
                },
            )

            try:
                response = self.llm.complete_with_tools(
                    messages=self._build_messages(state),
                    tools=self.tool_definitions,
                )

                request_duration_ms = int(
                    (perf_counter() - request_started_at) * 1000
                )

                self._record_event(
                    turn_id=turn_id,
                    event_type="llm_response_received",
                    state=state,
                    event_status="received",
                    event_data={
                        "round_number": state["round_number"],
                        "has_tool_calls": (
                            isinstance(response, dict)
                            and bool(response.get("tool_calls"))
                        ),
                    },
                    duration_ms=request_duration_ms,
                )

            except LLMRateLimitError as error:
                retry_after_at = None

                if error.retry_after_seconds is not None:
                    retry_after_at = (
                        datetime.now(timezone.utc)
                        + timedelta(
                            seconds=max(
                                0,
                                float(error.retry_after_seconds),
                            )
                        )
                    )

                try:
                    paused = self.turn_service.pause_for_retry(
                user_id=self.user_id,
                        turn_id=turn_id,
                        retry_after_at=retry_after_at,
                    )
                except Exception as pause_error:
                    raise AgentExecutionError(
                        "The LLM was rate-limited, but the agent turn "
                        "could not be moved into its retry state. "
                        "Inspect the persisted turn before attempting recovery."
                    ) from pause_error

                if not paused:
                    raise AgentExecutionError(
                        "The LLM was rate-limited, but the agent turn "
                        "could not be paused for retry."
                    )

                self._record_event(
                    turn_id=turn_id,
                    event_type="retry_scheduled",
                    state=state,
                    event_status="scheduled",
                    event_data={
                        "reason": "llm_rate_limit",
                        "retry_after_at": (
                            retry_after_at.isoformat()
                            if retry_after_at is not None
                            else None
                        ),
                    },
                )

                error.turn_id = str(turn_id)
                raise

            if not isinstance(response, dict):
                raise AgentExecutionError(
                    "LLM returned an invalid response."
                )

            assistant_message = self._normalize_json(response)

            if assistant_message.get("role") != "assistant":
                raise AgentExecutionError(
                    "LLM response must have the assistant role."
                )

            tool_calls = assistant_message.get("tool_calls") or []

            if not isinstance(tool_calls, list):
                raise AgentExecutionError(
                    "LLM tool_calls must be a list."
                )

            self._append_context_message(
                state,
                assistant_message,
            )

            round_number = state["round_number"]

            if not tool_calls:
                self._checkpoint(
                    turn_id=turn_id,
                    state=state,
                    messages_to_persist=[assistant_message],
                    message_keys=[
                        f"assistant:round:{round_number}"
                    ],
                )

                self.turn_service.complete_turn(
                user_id=self.user_id, turn_id=turn_id)

                self._record_event(
                    turn_id=turn_id,
                    event_type="turn_completed",
                    state=state,
                    event_status="completed",
                )

                return {
                    "status": "completed",
                    "turn_id": str(turn_id),
                    "reply": assistant_message.get("content") or "",
                }

            state["tool_calls"] = tool_calls
            state["current_tool_index"] = 0

            self._checkpoint(
                turn_id=turn_id,
                state=state,
                messages_to_persist=[assistant_message],
                message_keys=[
                    f"assistant:round:{round_number}"
                ],
            )

            result = self._process_tool_calls(
                turn_id,
                state,
            )

            if result is not None:
                return result

            state["round_number"] += 1
            state["tool_calls"] = []
            state["current_tool_index"] = 0

            self._save_state(turn_id, state)

        self.turn_service.complete_turn(
                user_id=self.user_id, turn_id=turn_id)

        self._record_event(
            turn_id=turn_id,
            event_type="turn_completed",
            state=state,
            event_status="completed",
        )

        return {
            "status": "completed",
            "turn_id": str(turn_id),
            "reply": (
                "Maximum tool execution rounds reached. "
                "Please provide another instruction."
            ),
        }

    # ---------------------------------------------------------
    # Tool authorization and validation
    # ---------------------------------------------------------

    def _prepare_tool(
        self,
        tool_name: str,
        arguments_json: str,
    ) -> tuple[
        Tool | None,
        dict[str, Any] | None,
        dict[str, Any] | None,
    ]:
        tool = self.tool_registry.get(tool_name)

        if tool is None:
            return None, None, {
                "error": f"Unknown tool: {tool_name}",
                "reason": "unknown_tool",
            }

        if not self.policy.is_allowed(tool.required_permission):
            return None, None, {
                "error": (
                    f"Permission denied: {tool.required_permission}"
                ),
                "reason": "permission_denied",
            }

        try:
            raw_arguments = json.loads(arguments_json)

            if not isinstance(raw_arguments, dict):
                raise ValueError(
                    "Tool arguments must be a JSON object."
                )

            native_arguments = tool.validate_argument_dict(
                raw_arguments
            )

            json_arguments = tool.serialize_arguments(
                native_arguments
            )

            return (
                tool,
                native_arguments,
                json_arguments,
            )

        except Exception as exc:
            return None, None, {
                "error": f"Invalid tool arguments: {str(exc)}",
                "reason": "invalid_arguments",
            }

    # ---------------------------------------------------------
    # Tool-call processing
    # ---------------------------------------------------------

    def _process_tool_calls(
        self,
        turn_id: UUID,
        state: dict[str, Any],
    ) -> dict[str, Any] | None:

        while state["current_tool_index"] < len(state["tool_calls"]):

            index = state["current_tool_index"]
            tool_call = state["tool_calls"][index]

            call_id, tool_name, arguments_json = (
                self._tool_call_parts(tool_call)
            )

            # Record the tool call proposed by the LLM.
            self._record_event(
                turn_id=turn_id,
                event_type="tool_call_proposed",
                state=state,
                event_status="proposed",
                tool_name=tool_name,
                tool_call_id=call_id,
                event_data={
                    "round_number": state["round_number"],
                    "tool_index": index,
                },
            )

            tool, native_arguments, json_arguments = (
                self._prepare_tool(
                    tool_name,
                    arguments_json,
                )
            )

            if tool is None:
                error_message = (
                    json_arguments.get("error", "Invalid tool call.")
                    if json_arguments is not None
                    else "Invalid tool call."
                )

                self._record_event(
                    turn_id=turn_id,
                    event_type="tool_call_rejected",
                    state=state,
                    event_status="rejected",
                    tool_name=tool_name,
                    tool_call_id=call_id,
                    event_data={
                        "reason": json_arguments.get(
                            "reason",
                            "tool_call_rejected",
                        ),
                    },
                )

                result = self._tool_error_result(
                    call_id,
                    tool_name,
                    error_message,
                )

                self._append_tool_result(
                    turn_id,
                    state,
                    result,
                )
                continue

            self._record_event(
                turn_id=turn_id,
                event_type="tool_call_validated",
                state=state,
                event_status="validated",
                tool_name=tool.name,
                tool_call_id=call_id,
                event_data={
                    "requires_approval": tool.requires_approval,
                },
            )

            precheck_result = self._check_tool_pre_execution(
                tool,
                native_arguments,
            )

            if precheck_result is not None:
                self._record_event(
                    turn_id=turn_id,
                    event_type="tool_call_rejected",
                    state=state,
                    event_status="rejected",
                    tool_name=tool.name,
                    tool_call_id=call_id,
                    event_data={
                        "reason": "pre_execution_check_failed",
                    },
                )

                result = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": tool.name,
                    "content": precheck_result,
                }

                self._append_tool_result(
                    turn_id,
                    state,
                    result,
                )
                continue

            if tool.requires_approval:
                self._create_approval_intent(
                    turn_id=turn_id,
                    state=state,
                    call_id=call_id,
                    tool_name=tool_name,
                    arguments=json_arguments,
                )

                return self._ensure_approval_request(
                    turn_id,
                    state,
                )

            result = self._execute_idempotent_tool(
                turn_id=turn_id,
                call_id=call_id,
                tool=tool,
                native_arguments=native_arguments,
                json_arguments=json_arguments,
            )

            self._append_tool_result(
                turn_id,
                state,
                result,
            )

        return None

    @staticmethod
    def _tool_error(
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "role": "tool",
            "tool_call_id": call_id,
            "name": tool_name,
            "content": "",
        }

    # ---------------------------------------------------------
    # Idempotent tool execution
    # ---------------------------------------------------------

    def _execute_idempotent_tool(
        self,
        turn_id: UUID,
        call_id: str,
        tool: Tool,
        native_arguments: dict[str, Any],
        json_arguments: dict[str, Any],
    ) -> dict[str, Any]:

        existing = self.idempotency_service.lookup(
                user_id=self.user_id,
            idempotency_key=call_id,
            tool_name=tool.name,
            arguments=json_arguments,
        )

        if existing is not None:
            return self._existing_operation_result(
                call_id,
                tool.name,
                existing,
            )

        claim = self.idempotency_service.claim(
                user_id=self.user_id,
            idempotency_key=call_id,
            tool_name=tool.name,
            arguments=json_arguments,
            lease_duration_seconds=LEASE_DURATION_SECONDS,
        )

        if claim.get("status") != "new":
            return self._existing_operation_result(
                call_id,
                tool.name,
                claim,
            )

        lease_token = claim.get("lease_token")

        if not lease_token:
            return self._tool_error_result(
                call_id,
                tool.name,
                "Tool execution was not claimed successfully.",
            )

        execution_started_at = perf_counter()

        self._record_event(
            turn_id=turn_id,
            event_type="tool_execution_started",
            tool_name=tool.name,
            tool_call_id=call_id,
            event_status="started",
        )

        # Execute the tool.
        try:
            result = tool.execute_validated(native_arguments)

            if not isinstance(result, str):
                raise TypeError(
                    "Tool execution must return a string."
                )

        except Exception:
            error_result = "Tool execution failed."

            try:
                finalized = self.idempotency_service.finish(
                user_id=self.user_id,
                    idempotency_key=call_id,
                    lease_token=lease_token,
                    result=error_result,
                    status="failed",
                )
            except Exception:
                finalized = False

            self._record_event(
                turn_id=turn_id,
                event_type="tool_execution_failed",
                tool_name=tool.name,
                tool_call_id=call_id,
                event_status=(
                    "failed" if finalized else "uncertain"
                ),
                event_data={
                    "outcome": (
                        "failed" if finalized else "uncertain"
                    ),
                    "finalization_persisted": finalized,
                },
                duration_ms=int(
                    (perf_counter() - execution_started_at) * 1000
                ),
            )

            if not finalized:
                return self._tool_error_result(
                    call_id,
                    tool.name,
                    (
                        "Tool execution failed and its final state "
                        "could not be persisted. Manual recovery "
                        "may be required."
                    ),
                )

            return self._tool_error_result(
                call_id,
                tool.name,
                error_result,
            )

        # Persist successful execution.
        try:
            finalized = self.idempotency_service.finish(
                user_id=self.user_id,
                idempotency_key=call_id,
                lease_token=lease_token,
                result=result,
                status="completed",
            )
        except Exception:
            finalized = False

        duration_ms = int(
            (perf_counter() - execution_started_at) * 1000
        )

        if not finalized:
            self._record_event(
                turn_id=turn_id,
                event_type="tool_execution_failed",
                tool_name=tool.name,
                tool_call_id=call_id,
                event_status="uncertain",
                event_data={
                    "outcome": "uncertain",
                    "reason": "completion_finalization_failed",
                    "finalization_persisted": False,
                },
                duration_ms=duration_ms,
            )

            return self._tool_error_result(
                call_id,
                tool.name,
                (
                    "Tool execution may have succeeded, but its "
                    "completion could not be persisted. The operation "
                    "requires recovery before it can be retried."
                ),
            )

        self._record_event(
            turn_id=turn_id,
            event_type="tool_execution_completed",
            tool_name=tool.name,
            tool_call_id=call_id,
            event_status="completed",
            duration_ms=duration_ms,
        )

        return {
            "role": "tool",
            "tool_call_id": call_id,
            "name": tool.name,
            "content": result,
        }

    def _existing_operation_result(
        self,
        call_id: str,
        tool_name: str,
        existing: dict[str, Any],
    ) -> dict[str, Any]:

        status = existing.get("status")
        result = existing.get("result")

        if status == "completed":
            return {
                "role": "tool",
                "tool_call_id": call_id,
                "name": tool_name,
                "content": (
                    result if isinstance(result, str)
                    else json.dumps(result)
                ),
            }

        messages = {
            "in_progress": (
                "This tool operation is already in progress."
            ),
            "failed": (
                result if isinstance(result, str)
                else "A previous execution of this tool failed."
            ),
            "recovery_required": (
                "This operation requires manual recovery before "
                "it can be executed again."
            ),
            "cancelled": (
                "This tool operation was cancelled."
            ),
            "conflict": (
                "The idempotency key conflicts with a different "
                "tool operation."
            ),
        }

        return self._tool_error_result(
            call_id,
            tool_name,
            messages.get(
                status,
                f"Tool operation has unexpected status: {status}",
            ),
        )

    @staticmethod
    def _tool_error_result(
        call_id: str,
        tool_name: str,
        message: str,
    ) -> dict[str, Any]:
        return {
            "role": "tool",
            "tool_call_id": call_id,
            "name": tool_name,
            "content": message,
        }

    # ---------------------------------------------------------
    # Approval creation and crash recovery
    # ---------------------------------------------------------

    def _create_approval_intent(
        self,
        turn_id: UUID,
        state: dict[str, Any],
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> None:
        state["pending_approval"] = {
            "approval_id": None,
            "tool_call_id": call_id,
            "tool_name": tool_name,
            "arguments": arguments,
            "approval_creation_pending": True,
        }

        self._save_state(
            turn_id,
            state,
        )

    def _ensure_approval_request(
        self,
        turn_id: UUID,
        state: dict[str, Any],
    ) -> dict[str, Any]:

        pending = state.get("pending_approval")

        if pending is None:
            raise AgentExecutionError(
                "Execution state does not contain a pending approval."
            )

        call_id = pending["tool_call_id"]
        tool_name = pending["tool_name"]
        arguments = pending["arguments"]

        approval = self.approval_service.create_approval(
                user_id=self.user_id,
            agent_turn_id=turn_id,
            idempotency_key=call_id,
            tool_name=tool_name,
            arguments=arguments,
        )

        pending["approval_id"] = approval["id"]
        pending["approval_creation_pending"] = False

        self._save_state(
            turn_id,
            state,
        )

        self._record_event(
            turn_id=turn_id,
            event_type="approval_requested",
            state=state,
            event_status="pending",
            tool_name=tool_name,
            tool_call_id=call_id,
            event_id=self._approval_event_id(
                approval["id"],
                "approval_requested",
            ),
        )

        return {
            "status": "approval_required",
            "turn_id": str(turn_id),
            "approval": approval,
        }

    # ---------------------------------------------------------
    # Approval decisions
    # ---------------------------------------------------------

    def decide_approval(
        self,
        approval_id: UUID,
        decision: str,
    ) -> dict[str, Any]:
        """
        Persist the human decision and record its Activity event.
        Tool execution remains a separate operation.
        """

        approval = self.approval_service.decide_approval(
                user_id=self.user_id,
            approval_id=approval_id,
            decision=decision,
        )

        event_type = (
            "approval_approved"
            if decision == "approved"
            else "approval_rejected"
        )

        self._record_event(
            turn_id=UUID(approval["agent_turn_id"]),
            event_type=event_type,
            event_status=decision,
            tool_name=approval["tool_name"],
            tool_call_id=approval["idempotency_key"],
            event_id=self._approval_event_id(
                approval["id"],
                event_type,
            ),
        )

        return {
            "status": "decision_recorded",
            "approval": approval,
        }

    def resume_after_approval(
        self,
        approval_id: UUID,
    ) -> dict[str, Any]:

        approval = self.approval_service.get_approval(
                user_id=self.user_id,
            approval_id=approval_id
        )

        if approval is None:
            raise ApprovalNotFoundError(
                "Approval request does not exist."
            )

        if approval["decision"] == "pending":
            raise AgentExecutionError(
                "Approval is still pending."
            )

        turn_id = UUID(approval["agent_turn_id"])

        turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

        if turn is None:
            raise AgentTurnNotFoundError(
                "The associated agent turn does not exist."
            )

        if turn["status"] == "completed":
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
                "turn_id": str(turn_id),
                "reply": reply,
            }

        if turn["status"] == "ready":
            self.turn_service.resume_turn(
                user_id=self.user_id, turn_id=turn_id)
            turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

        elif turn["status"] != "running":
            raise InvalidAgentTurnStateError(
                f"Cannot resume a turn in state {turn['status']}."
            )

        state = turn["execution_state"]
        pending = state.get("pending_approval")

        if pending is None:
            return self.recover_turn(turn_id)

        if pending["approval_id"] not in (None, str(approval_id)):
            raise AgentExecutionError(
                "The pending approval does not match this request."
            )

        if pending["tool_call_id"] != approval["idempotency_key"]:
            raise AgentExecutionError(
                "Approval idempotency key does not match the tool call."
            )

        if pending["tool_name"] != approval["tool_name"]:
            raise AgentExecutionError(
                "Approval tool name does not match the pending tool call."
            )

        if pending["arguments"] != approval["arguments"]:
            raise AgentExecutionError(
                "Approval arguments do not match the stored tool call."
            )

        call_id = pending["tool_call_id"]
        tool_name = pending["tool_name"]

        if approval["decision"] == "approved":
            tool = self.tool_registry.get(tool_name)

            if tool is None:
                result = self._tool_error_result(
                    call_id,
                    tool_name,
                    "The approved tool is no longer registered.",
                )

            elif not tool.requires_approval:
                result = self._tool_error_result(
                    call_id,
                    tool_name,
                    "The tool approval requirement has changed.",
                )

            elif not self.policy.is_allowed(tool.required_permission):
                result = self._tool_error_result(
                    call_id,
                    tool_name,
                    "Permission denied when resuming approved tool.",
                )

            else:
                try:
                    native_arguments = tool.validate_argument_dict(
                        approval["arguments"]
                    )

                    json_arguments = tool.serialize_arguments(
                        native_arguments
                    )

                    precheck_result = self._check_tool_pre_execution(
                        tool,
                        native_arguments,
                    )

                    if precheck_result is not None:
                        result = self._tool_error_result(
                            call_id,
                            tool_name,
                            precheck_result,
                        )

                    else:
                        result = self._execute_idempotent_tool(
                            turn_id=turn_id,
                            call_id=call_id,
                            tool=tool,
                            native_arguments=native_arguments,
                            json_arguments=json_arguments,
                        )

                except Exception as exc:
                    result = self._tool_error_result(
                        call_id,
                        tool_name,
                        f"Approved tool could not be executed: {str(exc)}",
                    )

        else:
            result = self._tool_error_result(
                call_id,
                tool_name,
                "The user rejected this tool execution.",
            )

        state["pending_approval"] = None

        self._append_tool_result(
            turn_id,
            state,
            result,
        )

        continuation = self._process_tool_calls(
            turn_id,
            state,
        )

        if continuation is not None:
            return continuation

        state["round_number"] += 1
        state["tool_calls"] = []
        state["current_tool_index"] = 0

        self._save_state(
            turn_id,
            state,
        )

        return self._drive_turn(
            turn_id,
            state,
        )

    # ---------------------------------------------------------
    # Tool result persistence
    # ---------------------------------------------------------

    def _append_tool_result(
        self,
        turn_id: UUID,
        state: dict[str, Any],
        result: dict[str, Any],
    ) -> None:

        call_id = result["tool_call_id"]

        self._append_context_message(
            state,
            result,
        )

        state["current_tool_index"] += 1

        self._checkpoint(
            turn_id=turn_id,
            state=state,
            messages_to_persist=[result],
            message_keys=[
                self._message_key("tool-result", call_id)
            ],
        )

    # ---------------------------------------------------------
    # Explicit rate-limit retry
    # ---------------------------------------------------------

    def retry_turn(
        self,
        turn_id: UUID,
    ) -> dict[str, Any]:
        """
        Explicitly resume an agent turn paused by an LLM rate limit.

        The persisted retry deadline is checked by the turn service.
        The status transition from waiting_for_retry to running is
        persisted before execution resumes.

        Recovery then continues from the saved execution state.
        Previously checkpointed tool results are not executed again.
        """
        turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

        if turn is None:
            raise AgentTurnNotFoundError(
                "Agent turn does not exist."
            )

        if turn["status"] != "waiting_for_retry":
            raise InvalidAgentTurnStateError(
                "Only a turn waiting for retry can be retried."
            )

        retry_after_at = turn.get("retry_after_at")

        resumed = self.turn_service.resume_after_retry(
                user_id=self.user_id,
            turn_id=turn_id,
        )

        if not resumed:
            raise InvalidAgentTurnStateError(
                "The agent turn could not be resumed for retry."
            )

        self._record_event(
            turn_id=turn_id,
            event_type="retry_started",
            state=turn["execution_state"],
            event_status="started",
            event_data={
                "retry_after_at": (
                    retry_after_at.isoformat()
                    if hasattr(retry_after_at, "isoformat")
                    else retry_after_at
                ),
            },
            event_id=uuid5(
                NAMESPACE_URL,
                f"agent-ppa:retry:{turn_id}:{retry_after_at}",
            ),
        )

        return self.recover_turn(turn_id)
        
    # ---------------------------------------------------------
    # Recovery entry point
    # ---------------------------------------------------------

    @staticmethod
    def _validate_recovered_approval(
        turn_id: UUID,
        pending: dict[str, Any],
        approval: dict[str, Any],
    ) -> None:
        """
        Verify that the persisted approval belongs to the exact
        pending tool call being recovered.
        """
        if approval["agent_turn_id"] != str(turn_id):
            raise AgentExecutionError(
                "Recovered approval belongs to a different agent turn."
            )

        if approval["idempotency_key"] != pending["tool_call_id"]:
            raise AgentExecutionError(
                "Recovered approval has a different idempotency key."
            )

        if approval["tool_name"] != pending["tool_name"]:
            raise AgentExecutionError(
                "Recovered approval has a different tool name."
            )

        if approval["arguments"] != pending["arguments"]:
            raise AgentExecutionError(
                "Recovered approval arguments do not match the saved intent."
            )

    def recover_turn(
        self,
        turn_id: UUID,
    ) -> dict[str, Any]:

        turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

        if turn is None:
            raise AgentTurnNotFoundError(
                "Agent turn does not exist."
            )

        # Waiting for retry is inspection only.
        # No recovery execution is taking place.
        if turn["status"] == "waiting_for_retry":
            return self._recover_turn_internal(turn_id)

        # Terminal or unsupported states do not need recovery events.
        if turn["status"] not in {
            "running",
            "ready",
            "waiting_for_approval",
        }:
            return self._recover_turn_internal(turn_id)

        recovery_id = uuid4()
        started_at = perf_counter()

        self._record_event(
            turn_id=turn_id,
            event_type="recovery_started",
            state=turn["execution_state"],
            event_status="started",
            event_data={
                "recovery_id": str(recovery_id),
            },
            event_id=uuid5(
                NAMESPACE_URL,
                f"agent-ppa:recovery:{recovery_id}:started",
            ),
        )

        # If this raises an exception, the started event remains.
        # This is useful evidence of an interrupted recovery.
        result = self._recover_turn_internal(turn_id)

        result_status = result.get("status")

        # A recovery that leaves the turn waiting for a human
        # or an explicit retry has not completed its work.
        if result_status not in {
            "approval_required",
            "waiting_for_retry",
        }:
            self._record_event(
                turn_id=turn_id,
                event_type="recovery_completed",
                state=turn["execution_state"],
                event_status="completed",
                event_data={
                    "recovery_id": str(recovery_id),
                    "result_status": result_status,
                },
                duration_ms=int(
                    (perf_counter() - started_at) * 1000
                ),
                event_id=uuid5(
                    NAMESPACE_URL,
                    f"agent-ppa:recovery:{recovery_id}:completed",
                ),
            )

        return result

    def _recover_turn_internal(
        self,
        turn_id: UUID,
    ) -> dict[str, Any]:

        turn = self.turn_service.get_turn(
                user_id=self.user_id, turn_id=turn_id)

        if turn is None:
            raise AgentTurnNotFoundError(
                "Agent turn does not exist."
            )

        state = turn["execution_state"]

        # -----------------------------------------------------
        # Rate-limit recovery: inspection only
        # -----------------------------------------------------
        if turn["status"] == "waiting_for_retry":
            return {
                "status": "waiting_for_retry",
                "turn_id": str(turn_id),
                "retry_after_at": turn.get("retry_after_at"),
            }

        # -----------------------------------------------------
        # Waiting for human approval
        # -----------------------------------------------------
        if turn["status"] == "waiting_for_approval":
            pending = state.get("pending_approval")

            if pending is None:
                raise AgentExecutionError(
                    "Waiting turn has no pending approval state."
                )

            approval = self.approval_service.get_by_idempotency_key(
                user_id=self.user_id,
                idempotency_key=pending["tool_call_id"]
            )

            if approval is None:
                raise AgentExecutionError(
                    "Waiting turn has no persisted approval request."
                )

            self._validate_recovered_approval(
                turn_id,
                pending,
                approval,
            )

            if approval["decision"] != "pending":
                raise AgentExecutionError(
                    "Waiting turn has an approval that is already decided."
                )

            pending["approval_id"] = approval["id"]
            pending["approval_creation_pending"] = False

            self._save_state(turn_id, state)

            return {
                "status": "approval_required",
                "turn_id": str(turn_id),
                "approval": approval,
            }

        # -----------------------------------------------------
        # Approval decision was committed; execution can resume
        # -----------------------------------------------------
        if turn["status"] == "ready":
            pending = state.get("pending_approval")

            if pending is None:
                raise AgentExecutionError(
                    "Ready turn has no pending approval state."
                )

            approval = self.approval_service.get_by_idempotency_key(
                user_id=self.user_id,
                idempotency_key=pending["tool_call_id"]
            )

            if approval is None:
                raise AgentExecutionError(
                    "Could not find the approval associated with this turn."
                )

            self._validate_recovered_approval(
                turn_id,
                pending,
                approval,
            )

            if approval["decision"] == "pending":
                raise AgentExecutionError(
                    "Ready turn has an approval that is still pending."
                )

            return self.resume_after_approval(
                UUID(approval["id"])
            )

        # -----------------------------------------------------
        # Recover interrupted execution
        # -----------------------------------------------------
        if turn["status"] == "running":
            pending = state.get("pending_approval")

            if pending is not None:
                approval = self.approval_service.get_by_idempotency_key(
                    user_id=self.user_id,
                    idempotency_key=pending["tool_call_id"]
                )

                if approval is None:
                    return self._ensure_approval_request(
                        turn_id,
                        state,
                    )

                self._validate_recovered_approval(
                    turn_id,
                    pending,
                    approval,
                )

                pending["approval_id"] = approval["id"]
                pending["approval_creation_pending"] = False

                self._save_state(turn_id, state)

                if approval["decision"] == "pending":
                    return {
                        "status": "approval_required",
                        "turn_id": str(turn_id),
                        "approval": approval,
                    }

                return self.resume_after_approval(
                    UUID(approval["id"])
                )

            # Continue an interrupted multi-tool sequence from its
            # persisted index. Previously checkpointed results are
            # not executed again.
            if state.get("tool_calls"):
                result = self._process_tool_calls(
                    turn_id,
                    state,
                )

                if result is not None:
                    return result

                state["round_number"] += 1
                state["tool_calls"] = []
                state["current_tool_index"] = 0

                self._save_state(
                    turn_id,
                    state,
                )

            return self._drive_turn(
                turn_id,
                state,
            )

        # -----------------------------------------------------
        # Terminal or unsupported state
        # -----------------------------------------------------
        return {
            "status": turn["status"],
            "turn_id": str(turn_id),
        }
