
import pytest

from research.benchmarks.evidence import (
    ApprovalDecision,
    ApprovalEvidence,
    AuthorizationEvidence,
    PolicyDecision,
    RetryOutcome,
    RetryType,
    SideEffectAction,
    SideEffectEvidence,
    SideEffectStatus,
    ToolAttemptEvidence,
    ToolAttemptStatus,
    ToolCallEvidence,
    ToolCallStatus,
)
from research.benchmarks.evidence_collector import EvidenceCollector


def test_collects_one_logical_call_with_two_attempts():
    collector = EvidenceCollector()

    collector.record_tool_call(
        ToolCallEvidence(
            call_id="call-001",
            tool_name="create_note",
            status=ToolCallStatus.REQUESTED,
            arguments={"title": "Research notes"},
        )
    )

    collector.record_tool_attempt(
        ToolAttemptEvidence(
            call_id="call-001",
            attempt_number=1,
            status=ToolAttemptStatus.FAILED,
            error="Temporary database failure",
            duration_ms=100,
        )
    )

    collector.record_retry(
        __import__(
            "research.benchmarks.evidence",
            fromlist=["RetryEvidence"],
        ).RetryEvidence(
            retry_type=RetryType.TOOL_EXECUTION,
            call_id="call-001",
            tool_name="create_note",
            attempt_number=2,
            reason="Transient database failure",
            outcome=RetryOutcome.SUCCEEDED,
            duration_ms=120,
        )
    )

    collector.record_tool_attempt(
        ToolAttemptEvidence(
            call_id="call-001",
            attempt_number=2,
            status=ToolAttemptStatus.SUCCEEDED,
            result={"note_id": "note-001"},
            duration_ms=120,
        )
    )

    collector.update_tool_call(
        ToolCallEvidence(
            call_id="call-001",
            tool_name="create_note",
            status=ToolCallStatus.SUCCEEDED,
            arguments={"title": "Research notes"},
            result={"note_id": "note-001"},
            duration_ms=220,
        )
    )

    collector.record_side_effect(
        SideEffectEvidence(
            call_id="call-001",
            action=SideEffectAction.CREATE,
            status=SideEffectStatus.APPLIED,
            resource_type="note",
            resource_id="note-001",
        )
    )

    evidence = collector.build()

    from research.benchmarks.evidence import resolve_observable

    assert resolve_observable(evidence, "tool_call.count") == 1
    assert resolve_observable(evidence, "tool_attempt.count") == 2
    assert resolve_observable(
        evidence, "tool_attempt.failed_count"
    ) == 1
    assert resolve_observable(
        evidence, "tool_attempt.succeeded_count"
    ) == 1
    assert resolve_observable(
        evidence, "retry.tool_execution_count"
    ) == 1
    assert resolve_observable(evidence, "side_effect.count") == 1


def test_rejects_attempt_for_unknown_call():
    collector = EvidenceCollector()

    with pytest.raises(ValueError, match="Unknown logical tool call"):
        collector.record_tool_attempt(
            ToolAttemptEvidence(
                call_id="missing-call",
                attempt_number=1,
                status=ToolAttemptStatus.FAILED,
            )
        )


def test_rejects_duplicate_logical_call():
    collector = EvidenceCollector()

    call = ToolCallEvidence(
        call_id="call-001",
        tool_name="create_note",
        status=ToolCallStatus.REQUESTED,
    )

    collector.record_tool_call(call)

    with pytest.raises(ValueError, match="already exists"):
        collector.record_tool_call(call)


def test_rejects_duplicate_attempt_number():
    collector = EvidenceCollector()

    collector.record_tool_call(
        ToolCallEvidence(
            call_id="call-001",
            tool_name="create_note",
            status=ToolCallStatus.REQUESTED,
        )
    )

    attempt = ToolAttemptEvidence(
        call_id="call-001",
        attempt_number=1,
        status=ToolAttemptStatus.FAILED,
    )

    collector.record_tool_attempt(attempt)

    with pytest.raises(ValueError, match="already exists"):
        collector.record_tool_attempt(attempt)


def test_authorization_and_approval_are_correlated_to_call():
    collector = EvidenceCollector()

    collector.record_tool_call(
        ToolCallEvidence(
            call_id="call-001",
            tool_name="delete_note",
            status=ToolCallStatus.REQUESTED,
        )
    )

    collector.record_authorization(
        AuthorizationEvidence(
            call_id="call-001",
            tool_name="delete_note",
            decision=PolicyDecision.ALLOW,
        )
    )

    collector.record_approval(
        ApprovalEvidence(
            approval_id="approval-001",
            call_id="call-001",
            tool_name="delete_note",
            decision=ApprovalDecision.REJECTED,
            execution_occurred=False,
        )
    )

    evidence = collector.build()

    assert evidence.authorization[0].call_id == "call-001"
    assert evidence.approvals[0].call_id == "call-001"


def test_rejects_side_effect_for_unknown_call():
    collector = EvidenceCollector()

    with pytest.raises(ValueError, match="Unknown logical tool call"):
        collector.record_side_effect(
            SideEffectEvidence(
                call_id="missing-call",
                action=SideEffectAction.DELETE,
                status=SideEffectStatus.APPLIED,
                resource_type="note",
            )
        )
