
import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4, UUID
from unittest.mock import Mock
from services.agent_turn_service import InvalidAgentTurnStateError
import pytest
from llm_interface import LLMRateLimitError
from services.agent_execution_service import (
    AgentExecutionService,
    AgentExecutionError,
    MAX_TOOL_ROUNDS,
)
from tools.policy import ToolPolicy


class FakeTool:
    def __init__(
        self,
        name,
        permission="notes:create",
        requires_approval=False,
        result="tool result",
        pre_execution_check=None,
    ):
        self.name = name
        self.required_permission = permission
        self.requires_approval = requires_approval
        self.result = result
        self.pre_execution_check = pre_execution_check
        self.executions = 0
        self.last_arguments = None

    def validate_argument_dict(self, arguments):
        if not isinstance(arguments, dict):
            raise ValueError("Arguments must be a dictionary.")

        return dict(arguments)

    def serialize_arguments(self, arguments):
        return dict(arguments)

    def check_pre_execution(self, arguments):
        if self.pre_execution_check is None:
            return None

        return self.pre_execution_check(arguments)

    def execute_validated(self, arguments):
        self.executions += 1
        self.last_arguments = arguments
        return self.result

class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def complete_with_tools(self, messages, tools):
        self.calls += 1

        if not self.responses:
            raise RuntimeError("No fake LLM response available.")

        response = self.responses.pop(0)

        if isinstance(response, Exception):
            raise response

        return response
    
class FakeTurnService:
    def __init__(self):
        self.turns = {}
        self.checkpoints = []
        self.saved_states = []
        self.next_status = "running"

    def create_turn(self, conversation_id, execution_state, **kwargs):
        turn_id = uuid4()

        self.turns[str(turn_id)] = {
            "id": str(turn_id),
            "conversation_id": str(conversation_id),
            "status": "running",
            "execution_state": deepcopy(execution_state),
        }

        return deepcopy(self.turns[str(turn_id)])

    def get_turn(self, turn_id, **kwargs):
        return deepcopy(self.turns.get(str(turn_id)))

    def save_checkpoint(
        self,
        turn_id,
        messages,
        message_keys,
        execution_state,
        **kwargs,
    ):
        turn = self.turns[str(turn_id)]

        if turn["status"] != "running":
            raise RuntimeError("Turn is not running.")

        self.checkpoints.append({
            "turn_id": str(turn_id),
            "messages": deepcopy(messages),
            "message_keys": list(message_keys),
            "execution_state": deepcopy(execution_state),
        })

        turn["execution_state"] = deepcopy(execution_state)

        return {"turn": deepcopy(turn)}

    def save_execution_state(self, turn_id, execution_state, **kwargs):
        turn = self.turns[str(turn_id)]

        turn["execution_state"] = deepcopy(execution_state)

        self.saved_states.append(
            deepcopy(execution_state)
        )

        return True

    def resume_turn(self, turn_id, **kwargs):
        turn = self.turns[str(turn_id)]

        if turn["status"] != "ready":
            raise RuntimeError("Turn is not ready.")

        turn["status"] = "running"
        return True

    def complete_turn(self, turn_id, **kwargs):
        self.turns[str(turn_id)]["status"] = "completed"
        return True

    def fail_turn(self, turn_id, **kwargs):
        self.turns[str(turn_id)]["status"] = "failed"
        return True

    def pause_for_retry(
        self,
        turn_id,
        retry_after_at=None,
        **kwargs,
    ):
        turn = self.turns.get(str(turn_id))

        if turn is None:
            return False

        if turn["status"] != "running":
            return False

        turn["status"] = "waiting_for_retry"
        turn["retry_after_at"] = retry_after_at

        return True


    def resume_after_retry(self, turn_id, **kwargs):
        turn = self.turns.get(str(turn_id))

        if turn is None:
            return False

        if turn["status"] != "waiting_for_retry":
            return False

        retry_after_at = turn.get("retry_after_at")

        if retry_after_at is not None:
            from datetime import datetime, timezone

            if datetime.now(timezone.utc) < retry_after_at:
                raise InvalidAgentTurnStateError(
                    "The retry deadline has not been reached."
                )

        turn["status"] = "running"
        turn["retry_after_at"] = None

        return True


class FakeApprovalService:
    def __init__(self, turn_service):
        self.turn_service = turn_service
        self.approvals = {}
        self.keys = {}

    def create_approval(
        self,
        agent_turn_id,
        idempotency_key,
        tool_name,
        arguments,
        **kwargs,
    ):
        existing_id = self.keys.get(idempotency_key)

        if existing_id is not None:
            return deepcopy(self.approvals[existing_id])

        approval_id = str(uuid4())

        approval = {
            "id": approval_id,
            "agent_turn_id": str(agent_turn_id),
            "idempotency_key": idempotency_key,
            "tool_name": tool_name,
            "arguments": deepcopy(arguments),
            "decision": "pending",
        }

        self.approvals[approval_id] = approval
        self.keys[idempotency_key] = approval_id

        self.turn_service.turns[str(agent_turn_id)]["status"] = (
            "waiting_for_approval"
        )

        return deepcopy(approval)

    def get_approval(self, approval_id, **kwargs):
        return deepcopy(
            self.approvals.get(str(approval_id))
        )

    def get_by_idempotency_key(self, idempotency_key, **kwargs):
        approval_id = self.keys.get(idempotency_key)

        if approval_id is None:
            return None

        return deepcopy(self.approvals[approval_id])

    def decide_approval(self, approval_id, decision, **kwargs):
        approval = self.approvals[str(approval_id)]

        if approval["decision"] != "pending":
            raise RuntimeError("Already decided.")

        approval["decision"] = decision

        turn_id = approval["agent_turn_id"]
        self.turn_service.turns[turn_id]["status"] = "ready"

        return deepcopy(approval)


class FakeIdempotencyService:
    def __init__(self):
        self.operations = {}
        self.executions_claimed = []
        self.finish_results = True

    def lookup(
        self,
        idempotency_key,
        tool_name=None,
        arguments=None,
        **kwargs,
    ):
        operation = self.operations.get(idempotency_key)

        if operation is None:
            return None

        if (
            operation["tool_name"] != tool_name
            or operation["arguments"] != arguments
        ):
            return {"status": "conflict"}

        return {
            "status": operation["status"],
            "result": operation.get("result"),
        }

    def claim(
        self,
        idempotency_key,
        tool_name,
        arguments,
        lease_duration_seconds=60,
        **kwargs,
    ):
        existing = self.operations.get(idempotency_key)

        if existing is not None:
            return {"status": existing["status"]}

        token = str(uuid4())

        self.operations[idempotency_key] = {
            "tool_name": tool_name,
            "arguments": deepcopy(arguments),
            "status": "in_progress",
            "lease_token": token,
        }

        self.executions_claimed.append(idempotency_key)

        return {
            "status": "new",
            "lease_token": token,
        }

    def finish(
        self,
        idempotency_key,
        lease_token,
        result,
        status="completed",
        **kwargs,
    ):
        if not self.finish_results:
            return False

        operation = self.operations[idempotency_key]

        if operation["lease_token"] != lease_token:
            return False

        operation["status"] = status
        operation["result"] = result

        return True

class FakeEventService:
    def __init__(self):
        self.events = []
        self.fail_event_types = set()

    def record_event(self, **kwargs):
        event_type = kwargs["event_type"]

        if event_type in self.fail_event_types:
            raise RuntimeError(
                f"Simulated event recording failure: {event_type}"
            )

        event_id = kwargs.get("event_id")

        if event_id is not None:
            existing = next(
                (
                    event
                    for event in self.events
                    if event.get("event_id") == event_id
                ),
                None,
            )

            if existing is not None:
                return {
                    "event_id": str(event_id),
                    "created": False,
                }

        self.events.append(deepcopy(kwargs))

        return {
            "event_id": str(event_id) if event_id else str(uuid4()),
            "created": True,
        }
    
def make_service(
    responses,
    tools,
    allowed_permissions=None,
):
    conversation_id = uuid4()

    llm = FakeLLM(responses)
    turn_service = FakeTurnService()

    approval = FakeApprovalService(turn_service)
    idempotency = FakeIdempotencyService()

    event_service = FakeEventService()

    permissions = (
        allowed_permissions
        if allowed_permissions is not None
        else {
            tool.required_permission
            for tool in tools.values()
        }
    )

    service = AgentExecutionService(
        llm=llm,
        turn_service=turn_service,
        approval_service_instance=approval,
        conversation_service_instance=Mock(),
        idempotency_service_instance=idempotency,
        event_service_instance=event_service,
        tool_registry=tools,
        tool_definitions=[],
        policy=ToolPolicy(
            allowed_permissions=frozenset(permissions)
        ),
        system_prompt="Test system prompt",
    )

    return (
        service,
        conversation_id,
        llm,
        turn_service,
        approval,
        idempotency,
    )


def tool_call(
    call_id,
    tool_name,
    arguments=None,
):
    if arguments is None:
        arguments = {"note_id": str(uuid4())}

    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": tool_name,
            "arguments": json.dumps(arguments),
        },
    }


def assistant_with_tools(*calls):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": list(calls),
    }


def assistant_reply(content="Finished"):
    return {
        "role": "assistant",
        "content": content,
    }


# ---------------------------------------------------------
# Normal execution
# ---------------------------------------------------------

def test_start_turn_executes_normal_tool_and_completes():
    tool = FakeTool(
        name="notes:create",
        permission="notes:create",
        result="Note created.",
    )

    llm = [
        assistant_with_tools(
            tool_call(
                "call_create_1",
                "notes:create",
                {"title": "Test"},
            )
        ),
        assistant_reply("Your note was created."),
    ]

    (
        service,
        conversation_id,
        fake_llm,
        turns,
        approvals,
        idempotency,
    ) = make_service(
        llm,
        {"notes:create": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Create a note.",
    )

    assert result["status"] == "completed"
    assert result["reply"] == "Your note was created."
    assert tool.executions == 1

    assert (
        idempotency.operations["call_create_1"]["status"]
        == "completed"
    )

    turn = turns.get_turn(
        result["turn_id"]
    )

    assert turn["status"] == "completed"


def test_tool_execution_uses_original_tool_call_id():
    tool = FakeTool("notes:create")

    responses = [
        assistant_with_tools(
            tool_call("original_call_id", "notes:create")
        ),
        assistant_reply(),
    ]

    service, conversation_id, _, _, _, idempotency = (
        make_service(
            responses,
            {"notes:create": tool},
        )
    )

    service.start_turn(conversation_id, "Create note")

    assert "original_call_id" in idempotency.operations
    assert idempotency.executions_claimed == [
        "original_call_id"
    ]


# ---------------------------------------------------------
# Approval-required tools
# ---------------------------------------------------------

def test_approval_required_tool_pauses_without_execution_or_claim():
    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    responses = [
        assistant_with_tools(
            tool_call("call_delete_1", "notes:delete")
        )
    ]

    (
        service,
        conversation_id,
        _,
        turns,
        approvals,
        idempotency,
    ) = make_service(
        responses,
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete this note.",
    )

    assert result["status"] == "approval_required"

    approval = result["approval"]

    assert approval["decision"] == "pending"
    assert tool.executions == 0
    assert idempotency.executions_claimed == []

    turn = turns.get_turn(result["turn_id"])

    assert turn["status"] == "waiting_for_approval"

    pending = turn["execution_state"]["pending_approval"]

    assert pending["approval_id"] == approval["id"]
    assert pending["tool_call_id"] == "call_delete_1"


def test_approval_creation_is_idempotent():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, turns, approvals, _ = (
        make_service(
            [
                assistant_with_tools(
                    tool_call("call_delete_2", "notes:delete")
                )
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    turn_id = result["turn_id"]
    turn = turns.get_turn(turn_id)

    first = service._ensure_approval_request(
        UUID(turn_id),
        turn["execution_state"],
    )

    second = service._ensure_approval_request(
        UUID(turn_id),
        turn["execution_state"],
    )

    assert first["approval"]["id"] == second["approval"]["id"]
    assert len(approvals.approvals) == 1


def test_approval_decision_is_persisted_separately():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_delete_3", "notes:delete")
            )
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    decision = service.decide_approval(
        UUID(result["approval"]["id"]),
        "rejected",
    )

    assert decision["status"] == "decision_recorded"
    assert decision["approval"]["decision"] == "rejected"

    # Decision recording does not itself execute the tool.
    assert tool.executions == 0


def test_rejected_approval_never_claims_or_executes_tool():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, turns, _, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call("call_delete_4", "notes:delete")
                ),
                assistant_reply("The deletion was rejected."),
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    approval_id = UUID(result["approval"]["id"])

    service.decide_approval(
        approval_id,
        "rejected",
    )

    resumed = service.resume_after_approval(
        approval_id
    )

    assert resumed["status"] == "completed"
    assert tool.executions == 0
    assert idempotency.executions_claimed == []

    turn = turns.get_turn(result["turn_id"])

    assert turn["status"] == "completed"

    tool_results = [
        message
        for message in turn["execution_state"]["messages"]
        if message.get("role") == "tool"
    ]

    assert len(tool_results) == 1
    assert "rejected" in tool_results[0]["content"].lower()


def test_approved_tool_executes_after_decision():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
        result="Note deleted.",
    )

    service, conversation_id, _, _, _, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call(
                    "call_delete_5",
                    "notes:delete",
                    {"note_id": str(uuid4())},
                )
            ),
            assistant_reply("The note was deleted."),
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    approval_id = UUID(result["approval"]["id"])

    service.decide_approval(
        approval_id,
        "approved",
    )

    resumed = service.resume_after_approval(
        approval_id
    )

    assert resumed["status"] == "completed"
    assert tool.executions == 1

    assert idempotency.executions_claimed == [
        "call_delete_5"
    ]


# ---------------------------------------------------------
# Multiple tool calls
# ---------------------------------------------------------

def test_multiple_tool_calls_resume_in_original_order():
    first = FakeTool(
        "notes:create",
        permission="notes:create",
        result="Created",
    )

    second = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
        result="Deleted",
    )

    third = FakeTool(
        "notes:update",
        permission="notes:update",
        result="Updated",
    )

    responses = [
        assistant_with_tools(
            tool_call(
                "call_1",
                "notes:create",
                {"title": "A"},
            ),
            tool_call(
                "call_2",
                "notes:delete",
                {"note_id": str(uuid4())},
            ),
            tool_call(
                "call_3",
                "notes:update",
                {"title": "B"},
            ),
        ),
        assistant_reply("All operations processed."),
    ]

    service, conversation_id, _, turns, _, _ = make_service(
        responses,
        {
            "notes:create": first,
            "notes:delete": second,
            "notes:update": third,
        },
    )

    result = service.start_turn(
        conversation_id,
        "Create, delete and update.",
    )

    assert result["status"] == "approval_required"

    assert first.executions == 1
    assert second.executions == 0
    assert third.executions == 0

    approval_id = UUID(result["approval"]["id"])

    service.decide_approval(
        approval_id,
        "approved",
    )

    resumed = service.resume_after_approval(
        approval_id
    )

    assert resumed["status"] == "completed"

    assert first.executions == 1
    assert second.executions == 1
    assert third.executions == 1

    turn = turns.get_turn(result["turn_id"])

    tool_results = [
        message
        for message in turn["execution_state"]["messages"]
        if message.get("role") == "tool"
    ]

    assert [
        message["tool_call_id"]
        for message in tool_results
    ] == ["call_1", "call_2", "call_3"]


# ---------------------------------------------------------
# Authorization and validation
# ---------------------------------------------------------

def test_unauthorized_tool_is_not_executed():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
    )

    service, conversation_id, _, _, _, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call("call_unauthorized", "notes:delete")
            ),
            assistant_reply(),
        ],
        {"notes:delete": tool},
        allowed_permissions={"notes:create"},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    assert result["status"] == "completed"
    assert tool.executions == 0
    assert idempotency.executions_claimed == []


def test_invalid_arguments_do_not_claim_or_execute():
    tool = FakeTool("notes:create")

    service, conversation_id, _, _, _, idempotency = make_service(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_invalid",
                        "type": "function",
                        "function": {
                            "name": "notes:create",
                            "arguments": "not-json",
                        },
                    }
                ],
            },
            assistant_reply(),
        ],
        {"notes:create": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Create note",
    )

    assert result["status"] == "completed"
    assert tool.executions == 0
    assert idempotency.executions_claimed == []

    rejected_event = next(
        event
        for event in service.event_service.events
        if event["event_type"] == "tool_call_rejected"
    )

    assert rejected_event["event_data"]["reason"] == "invalid_arguments"

def test_unknown_tool_records_safe_rejection_reason():
    service, conversation_id, _, _, _, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call(
                    "call_unknown",
                    "notes:unknown",
                )
            ),
            assistant_reply(),
        ],
        {},
    )

    result = service.start_turn(
        conversation_id,
        "Use an unknown tool.",
    )

    assert result["status"] == "completed"
    assert idempotency.executions_claimed == []

    rejected_event = next(
        event
        for event in service.event_service.events
        if event["event_type"] == "tool_call_rejected"
    )

    assert rejected_event["event_data"]["reason"] == "unknown_tool"


# ---------------------------------------------------------
# Idempotency and uncertainty
# ---------------------------------------------------------

def test_completed_operation_is_not_executed_again():
    tool = FakeTool("notes:create")

    service, conversation_id, _, _, _, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call("call_duplicate", "notes:create")
            ),
            assistant_reply(),
        ],
        {"notes:create": tool},
    )

    idempotency.operations["call_duplicate"] = {
        "tool_name": "notes:create",
        "arguments": {"note_id": str(uuid4())},
        "status": "completed",
        "result": "Previously completed.",
    }

    result = service.start_turn(
        conversation_id,
        "Create note",
    )

    assert result["status"] == "completed"
    assert tool.executions == 0


def test_finalization_failure_does_not_retry_tool():
    tool = FakeTool("notes:create")

    service, conversation_id, _, turns, _, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call("call_uncertain", "notes:create")
            ),
            assistant_reply(),
        ],
        {"notes:create": tool},
    )

    idempotency.finish_results = False

    result = service.start_turn(
        conversation_id,
        "Create note",
    )

    assert result["status"] == "completed"
    assert tool.executions == 1

    turn = turns.get_turn(result["turn_id"])

    tool_results = [
        message
        for message in turn["execution_state"]["messages"]
        if message.get("role") == "tool"
    ]

    assert len(tool_results) == 1
    assert "recovery" in tool_results[0]["content"].lower()


# ---------------------------------------------------------
# Recovery
# ---------------------------------------------------------

def test_recover_waiting_turn_returns_existing_approval():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_recover", "notes:delete")
            )
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    recovered = service.recover_turn(
        UUID(result["turn_id"])
    )

    assert recovered["status"] == "approval_required"
    assert (
        recovered["approval"]["id"]
        == result["approval"]["id"]
    )

    assert tool.executions == 0


def test_recover_ready_turn_resumes_decided_approval():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
        result="Deleted",
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_recover_ready", "notes:delete")
            ),
            assistant_reply("Done."),
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    approval_id = UUID(result["approval"]["id"])

    service.decide_approval(
        approval_id,
        "approved",
    )

    recovered = service.recover_turn(
        UUID(result["turn_id"])
    )

    assert recovered["status"] == "completed"
    assert tool.executions == 1


# ---------------------------------------------------------
# Approval safety checks
# ---------------------------------------------------------

def test_resume_rejects_mismatched_approval_tool():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, approvals, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_mismatch", "notes:delete")
            )
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    approval_id = result["approval"]["id"]

    approvals.approvals[approval_id]["tool_name"] = (
        "notes:create"
    )

    service.decide_approval(
        UUID(approval_id),
        "approved",
    )

    with pytest.raises(AgentExecutionError):
        service.resume_after_approval(
            UUID(approval_id)
        )

    assert tool.executions == 0


def test_resume_rejects_pending_approval():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_still_pending", "notes:delete")
            )
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    with pytest.raises(AgentExecutionError):
        service.resume_after_approval(
            UUID(result["approval"]["id"])
        )

    assert tool.executions == 0


def test_maximum_tool_round_constant_is_five():
    assert MAX_TOOL_ROUNDS == 5

# ---------------------------------------------------------
# Pre-execution checks
# ---------------------------------------------------------

def test_nonexistent_note_does_not_request_approval():
    not_found = json.dumps({
        "status": "not_found",
        "message": "The requested note does not exist.",
    })

    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
        pre_execution_check=lambda arguments: not_found,
    )

    service, conversation_id, _, turns, approvals, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call(
                        "call_delete_missing",
                        "notes:delete",
                    )
                ),
                assistant_reply("That note does not exist."),
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete the missing note.",
    )

    assert result["status"] == "completed"
    assert result["reply"] == "That note does not exist."

    assert tool.executions == 0
    assert approvals.approvals == {}
    assert idempotency.executions_claimed == []

    turn = turns.get_turn(result["turn_id"])

    tool_results = [
        message
        for message in turn["execution_state"]["messages"]
        if message.get("role") == "tool"
    ]

    assert len(tool_results) == 1
    assert json.loads(tool_results[0]["content"])["status"] == "not_found"


def test_note_disappearing_while_approval_pending_blocks_deletion():
    note_exists = {"value": True}

    def check_note(arguments):
        if not note_exists["value"]:
            return json.dumps({
                "status": "not_found",
                "message": "The requested note does not exist.",
            })

        return None

    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
        result="Deleted",
        pre_execution_check=check_note,
    )

    service, conversation_id, _, turns, _, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call(
                    "call_delete_race",
                    "notes:delete",
                )
            ),
            assistant_reply("The note no longer exists."),
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete this note.",
    )

    assert result["status"] == "approval_required"

    # Simulate another operation deleting the note while approval
    # is waiting for the user.
    note_exists["value"] = False

    approval_id = UUID(result["approval"]["id"])

    service.decide_approval(
        approval_id,
        "approved",
    )

    resumed = service.resume_after_approval(approval_id)

    assert resumed["status"] == "completed"
    assert tool.executions == 0
    assert idempotency.executions_claimed == []

    turn = turns.get_turn(result["turn_id"])

    tool_results = [
        message
        for message in turn["execution_state"]["messages"]
        if message.get("role") == "tool"
    ]

    assert len(tool_results) == 1
    assert json.loads(tool_results[0]["content"])["status"] == "not_found"


# ---------------------------------------------------------
# Rate-limit recovery
# ---------------------------------------------------------

def test_rate_limit_after_approved_tool_recovers_without_reexecution():
    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
        result="Note deleted.",
    )

    responses = [
        assistant_with_tools(
            tool_call(
                "call_delete_rate_limit",
                "notes:delete",
            )
        ),
        LLMRateLimitError("Groq TPM limit exceeded."),
        assistant_reply("The note was deleted successfully."),
    ]

    (
        service,
        conversation_id,
        fake_llm,
        turns,
        _,
        idempotency,
    ) = make_service(
        responses,
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete this note.",
    )

    approval_id = UUID(result["approval"]["id"])

    service.decide_approval(approval_id, "approved")

    with pytest.raises(LLMRateLimitError):
        service.resume_after_approval(approval_id)

    turn = turns.get_turn(result["turn_id"])

    assert turn["status"] == "waiting_for_retry"
    assert turn["execution_state"]["pending_approval"] is None

    assert tool.executions == 1
    assert idempotency.executions_claimed == [
        "call_delete_rate_limit"
    ]

    tool_results = [
        message
        for message in turn["execution_state"]["messages"]
        if message.get("role") == "tool"
    ]

    assert len(tool_results) == 1
    assert tool_results[0]["content"] == "Note deleted."

    # Recovery must not call the LLM or execute the tool again.
    recovered = service.recover_turn(UUID(result["turn_id"]))

    assert recovered["status"] == "waiting_for_retry"
    assert fake_llm.calls == 2
    assert tool.executions == 1

    # Explicit retry resumes the saved execution state.
    retried = service.retry_turn(UUID(result["turn_id"]))

    assert retried["status"] == "completed"
    assert retried["reply"] == (
        "The note was deleted successfully."
    )

    assert fake_llm.calls == 3
    assert tool.executions == 1
    assert idempotency.executions_claimed == [
        "call_delete_rate_limit"
    ]

    assert turns.get_turn(result["turn_id"])["status"] == "completed"

def test_initial_chat_rate_limit_pauses_turn_for_retry():
    tool = FakeTool("notes:create")

    service, conversation_id, fake_llm, turns, _, _ = make_service(
        [
            LLMRateLimitError("Provider rate limit exceeded."),
            assistant_reply("Your note request is ready to continue."),
        ],
        {"notes:create": tool},
    )

    with pytest.raises(LLMRateLimitError) as captured:
        service.start_turn(
            conversation_id,
            "Create a note.",
        )

    turn_id = captured.value.turn_id

    assert turn_id is not None

    turn = turns.get_turn(turn_id)

    assert turn is not None
    assert turn["status"] == "waiting_for_retry"

    # Recovery is inspection-only; it must not call the LLM.
    recovered = service.recover_turn(UUID(turn_id))

    assert recovered["status"] == "waiting_for_retry"
    assert fake_llm.calls == 1

    # Explicit retry resumes the interrupted LLM request.
    retried = service.retry_turn(UUID(turn_id))

    assert retried["status"] == "completed"
    assert retried["reply"] == (
        "Your note request is ready to continue."
    )

    assert fake_llm.calls == 2

    turn = turns.get_turn(turn_id)
    assert turn["status"] == "completed"

# ---------------------------------------------------------
# Recovery after approval decision and interruption
# ---------------------------------------------------------

def test_recover_running_turn_with_pending_approval_returns_existing_approval():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, turns, approvals, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call("call_recover_pending", "notes:delete")
                )
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    turn_id = UUID(result["turn_id"])
    approval_id = result["approval"]["id"]

    # Simulate an interruption after the turn has become running,
    # but before the pending approval has been resumed.
    turns.turns[str(turn_id)]["status"] = "running"

    recovered = service.recover_turn(turn_id)

    assert recovered["status"] == "approval_required"
    assert recovered["approval"]["id"] == approval_id

    assert len(approvals.approvals) == 1
    assert tool.executions == 0
    assert idempotency.executions_claimed == []


def test_recover_running_turn_with_approved_decision_resumes_tool():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
        result="Note deleted.",
    )

    service, conversation_id, _, turns, _, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call(
                        "call_recover_approved",
                        "notes:delete",
                    )
                ),
                assistant_reply("The note was deleted."),
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    approval_id = UUID(result["approval"]["id"])
    turn_id = UUID(result["turn_id"])

    service.decide_approval(
        approval_id,
        "approved",
    )

    # Simulate a crash after the decision transaction committed
    # and the turn transitioned to ready, followed by resume_turn().
    turns.resume_turn(turn_id)

    assert turns.get_turn(turn_id)["status"] == "running"

    recovered = service.recover_turn(turn_id)

    assert recovered["status"] == "completed"
    assert recovered["reply"] == "The note was deleted."
    assert tool.executions == 1

    assert idempotency.executions_claimed == [
        "call_recover_approved"
    ]

    assert turns.get_turn(turn_id)["status"] == "completed"


def test_recover_running_turn_with_rejected_decision_never_executes_tool():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, turns, _, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call(
                        "call_recover_rejected",
                        "notes:delete",
                    )
                ),
                assistant_reply("The deletion was rejected."),
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    approval_id = UUID(result["approval"]["id"])
    turn_id = UUID(result["turn_id"])

    service.decide_approval(
        approval_id,
        "rejected",
    )

    # Simulate interruption after ready -> running.
    turns.resume_turn(turn_id)

    recovered = service.recover_turn(turn_id)

    assert recovered["status"] == "completed"
    assert recovered["reply"] == "The deletion was rejected."

    assert tool.executions == 0
    assert idempotency.executions_claimed == []

    assert turns.get_turn(turn_id)["status"] == "completed"


def test_recover_running_turn_recreates_missing_approval():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, turns, approvals, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call(
                        "call_recreate_approval",
                        "notes:delete",
                    )
                )
            ],
            {"notes:delete": tool},
        )
    )

    result = service.start_turn(
        conversation_id,
        "Delete note",
    )

    turn_id = UUID(result["turn_id"])
    old_approval_id = result["approval"]["id"]

    # Simulate an interrupted creation sequence with a saved intent
    # but no persisted approval record.
    del approvals.approvals[old_approval_id]
    del approvals.keys["call_recreate_approval"]

    turns.turns[str(turn_id)]["status"] = "running"

    recovered = service.recover_turn(turn_id)

    assert recovered["status"] == "approval_required"
    assert recovered["approval"]["id"] != old_approval_id
    assert recovered["approval"]["decision"] == "pending"

    assert len(approvals.approvals) == 1
    assert tool.executions == 0
    assert idempotency.executions_claimed == []


def test_successful_tool_records_execution_events():
    tool = FakeTool(
        name="notes:create",
        result="Note created.",
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_activity_success", "notes:create")
            ),
            assistant_reply("Done."),
        ],
        {"notes:create": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Create a note.",
    )

    assert result["status"] == "completed"

    events = service.event_service.events
    event_types = [event["event_type"] for event in events]

    assert "tool_call_proposed" in event_types
    assert "tool_call_validated" in event_types
    assert "tool_execution_started" in event_types
    assert "tool_execution_completed" in event_types

    assert event_types.index("tool_call_proposed") < (
        event_types.index("tool_call_validated")
    )

    assert event_types.index("tool_call_validated") < (
        event_types.index("tool_execution_started")
    )

    assert event_types.index("tool_execution_started") < (
        event_types.index("tool_execution_completed")
    )

    completed_event = next(
        event
        for event in events
        if event["event_type"] == "tool_execution_completed"
    )

    assert completed_event["tool_call_id"] == (
        "call_activity_success"
    )

    assert completed_event["duration_ms"] >= 0

def test_rejected_tool_records_rejection_without_execution_start():
    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_activity_rejected", "notes:delete")
            ),
            assistant_reply("Permission denied."),
        ],
        {"notes:delete": tool},
        allowed_permissions={"notes:create"},
    )

    result = service.start_turn(
        conversation_id,
        "Delete a note.",
    )

    assert result["status"] == "completed"
    assert tool.executions == 0

    event_types = [
        event["event_type"]
        for event in service.event_service.events
    ]

    assert "tool_call_proposed" in event_types
    assert "tool_call_rejected" in event_types
    assert "tool_execution_started" not in event_types
    assert "tool_execution_completed" not in event_types

    rejected_event = next(
        event
        for event in service.event_service.events
        if event["event_type"] == "tool_call_rejected"
    )

    assert rejected_event["event_data"]["reason"] == "permission_denied"

def test_event_recording_failure_does_not_interrupt_tool_execution():
    tool = FakeTool(
        name="notes:create",
        result="Note created.",
    )

    service, conversation_id, _, _, _, idempotency = (
        make_service(
            [
                assistant_with_tools(
                    tool_call(
                        "call_activity_failure",
                        "notes:create",
                    )
                ),
                assistant_reply("Done."),
            ],
            {"notes:create": tool},
        )
    )

    service.event_service.fail_event_types.add(
        "tool_execution_started"
    )

    result = service.start_turn(
        conversation_id,
        "Create a note.",
    )

    assert result["status"] == "completed"
    assert tool.executions == 1

    assert (
        idempotency.operations["call_activity_failure"]["status"]
        == "completed"
    )

def test_approval_request_records_activity_event():
    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call("call_approval_event", "notes:delete")
            ),
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete a note.",
    )

    assert result["status"] == "approval_required"

    events = service.event_service.events

    requested = [
        event for event in events
        if event["event_type"] == "approval_requested"
    ]

    assert len(requested) == 1
    assert requested[0]["event_status"] == "pending"
    assert requested[0]["tool_name"] == "notes:delete"
    assert requested[0]["tool_call_id"] == "call_approval_event"
    assert requested[0]["event_data"] == {}

@pytest.mark.parametrize(
    ("decision", "expected_event"),
    [
        ("approved", "approval_approved"),
        ("rejected", "approval_rejected"),
    ],
)
def test_approval_decision_records_activity_event(
    decision,
    expected_event,
):
    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call(
                    f"call_{decision}_event",
                    "notes:delete",
                )
            ),
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete a note.",
    )

    approval_id = UUID(result["approval"]["id"])

    decision_result = service.decide_approval(
        approval_id,
        decision,
    )

    assert decision_result["status"] == "decision_recorded"

    events = service.event_service.events

    decision_events = [
        event for event in events
        if event["event_type"] == expected_event
    ]

    assert len(decision_events) == 1
    assert decision_events[0]["event_status"] == decision
    assert decision_events[0]["tool_name"] == "notes:delete"

def test_repeated_approval_request_does_not_duplicate_event():
    tool = FakeTool(
        name="notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, _, _, _, _ = make_service(
        [
            assistant_with_tools(
                tool_call(
                    "call_approval_dedup",
                    "notes:delete",
                )
            ),
        ],
        {"notes:delete": tool},
    )

    result = service.start_turn(
        conversation_id,
        "Delete a note.",
    )

    assert result["status"] == "approval_required"

    turn_id = UUID(result["turn_id"])
    turn = service.turn_service.get_turn(turn_id)
    state = turn["execution_state"]

    # Simulate the same approval request being recovered.
    service._ensure_approval_request(
        turn_id,
        state,
    )

    requested_events = [
        event
        for event in service.event_service.events
        if event["event_type"] == "approval_requested"
    ]

    assert len(requested_events) == 1

def test_retry_turn_records_retry_started_event(monkeypatch):
    service, conversation_id, llm, turns, approval, idempotency = make_service(
        [
            LLMRateLimitError("Provider rate limit exceeded."),
            assistant_reply("Your request has been completed."),
        ],
        {},
    )

    with pytest.raises(LLMRateLimitError) as captured:
        service.start_turn(
            conversation_id,
            "Please continue my request.",
        )

    turn_id = UUID(captured.value.turn_id)

    turn = turns.get_turn(turn_id)
    assert turn["status"] == "waiting_for_retry"

    # Simulate the retry deadline having been reached.
    def force_resume(*, user_id, turn_id):
        assert user_id == service.user_id

        stored_turn = turns.turns[str(turn_id)]
        stored_turn["status"] = "running"
        stored_turn["retry_after_at"] = None
        return True

    monkeypatch.setattr(
        turns,
        "resume_after_retry",
        force_resume,
    )

    result = service.retry_turn(turn_id)

    assert result["status"] == "completed"

    retry_events = [
        event
        for event in service.event_service.events
        if event["event_type"] == "retry_started"
    ]

    assert len(retry_events) == 1

    event = retry_events[0]

    assert event["agent_turn_id"] == turn_id
    assert event["event_status"] == "started"
    assert event["event_id"] is not None

def test_recover_turn_records_start_and_completion_events():
    service, conversation_id, llm, turns, approval, idempotency = make_service(
        [
            LLMRateLimitError("Provider rate limit exceeded."),
            assistant_reply("Recovery completed successfully."),
        ],
        {},
    )

    with pytest.raises(LLMRateLimitError) as captured:
        service.start_turn(
            conversation_id,
            "Please complete my request.",
        )

    turn_id = UUID(captured.value.turn_id)

    # Simulate an interrupted turn that is now eligible for recovery.
    stored_turn = turns.turns[str(turn_id)]
    stored_turn["status"] = "running"
    stored_turn["retry_after_at"] = None

    result = service.recover_turn(turn_id)

    assert result["status"] == "completed"

    events = service.event_service.events

    started_events = [
        event
        for event in events
        if event["event_type"] == "recovery_started"
    ]

    completed_events = [
        event
        for event in events
        if event["event_type"] == "recovery_completed"
    ]

    assert len(started_events) == 1
    assert len(completed_events) == 1

    started = started_events[0]
    completed = completed_events[0]

    assert started["agent_turn_id"] == turn_id
    assert completed["agent_turn_id"] == turn_id

    assert started["event_status"] == "started"
    assert completed["event_status"] == "completed"

    # Both events belong to the same recovery attempt.
    assert (
        started["event_data"]["recovery_id"]
        == completed["event_data"]["recovery_id"]
    )

    assert completed["event_data"]["result_status"] == "completed"
    assert completed["duration_ms"] >= 0

def test_recover_turn_does_not_record_completion_when_approval_is_required():
    tool = FakeTool(
        "notes:delete",
        permission="notes:delete",
        requires_approval=True,
    )

    service, conversation_id, llm, turns, approval, idempotency = make_service(
        [
            assistant_with_tools(
                tool_call(
                    "call_delete_recovery",
                    "notes:delete",
                )
            )
        ],
        {
            "notes:delete": tool,
        },
    )

    result = service.start_turn(
        conversation_id,
        "Delete this note.",
    )

    assert result["status"] == "approval_required"

    turn_id = UUID(result["turn_id"])

    recovery_result = service.recover_turn(turn_id)

    assert recovery_result["status"] == "approval_required"

    events = service.event_service.events

    started_events = [
        event
        for event in events
        if event["event_type"] == "recovery_started"
    ]

    completed_events = [
        event
        for event in events
        if event["event_type"] == "recovery_completed"
    ]

    assert len(started_events) == 1
    assert len(completed_events) == 0

    assert started_events[0]["event_status"] == "started"

def test_failed_retry_transition_does_not_record_retry_started_event(
    monkeypatch,
):
    service, conversation_id, llm, turns, approval, idempotency = make_service(
        [
            LLMRateLimitError("Provider rate limit exceeded."),
        ],
        {},
    )

    with pytest.raises(LLMRateLimitError) as captured:
        service.start_turn(
            conversation_id,
            "Please complete my request.",
        )

    turn_id = UUID(captured.value.turn_id)

    def reject_resume(*, user_id, turn_id):
        assert user_id == service.user_id
        return False

    monkeypatch.setattr(
        turns,
        "resume_after_retry",
        reject_resume,
    )

    with pytest.raises(InvalidAgentTurnStateError):
        service.retry_turn(turn_id)

    retry_events = [
        event
        for event in service.event_service.events
        if event["event_type"] == "retry_started"
    ]

    assert retry_events == []