import type { AgentEvent } from "../../services/activityService";

interface Props {
  event: AgentEvent;
}

const EVENT_LABELS: Record<string, string> = {
  turn_started: "Assistant started processing",
  llm_request_started: "Assistant started an LLM request",
  llm_response_received: "Assistant received an LLM response",
  tool_call_proposed: "Assistant requested a tool",
  tool_call_validated: "Tool request passed validation",
  tool_call_rejected: "Tool request was rejected",
  tool_execution_started: "Tool execution started",
  tool_execution_completed: "Tool completed successfully",
  tool_execution_failed: "Tool execution failed",
  approval_requested: "Human approval requested",
  approval_approved: "Action approved",
  approval_rejected: "Action rejected",
  retry_scheduled: "Execution retry scheduled",
  retry_started: "Execution retry started",
  recovery_started: "Execution recovery started",
  recovery_completed: "Execution recovery completed",
  turn_completed: "Request completed successfully",
  turn_failed: "Request failed",
};

function getEventLabel(event: AgentEvent): string {
  return (
    EVENT_LABELS[event.event_type] ??
    event.event_type.replaceAll("_", " ")
  );
}

function getEventTone(eventType: string): string {
  if (
    eventType.includes("failed") ||
    eventType.includes("rejected")
  ) {
    return "danger";
  }

  if (
    eventType.includes("completed") ||
    eventType === "approval_approved"
  ) {
    return "success";
  }

  if (
    eventType.includes("approval_requested") ||
    eventType.includes("retry") ||
    eventType.includes("recovery")
  ) {
    return "warning";
  }

  return "info";
}

function getEventIcon(eventType: string): string {
  if (
    eventType.includes("failed") ||
    eventType.includes("rejected")
  ) {
    return "!";
  }

  if (eventType.includes("approval")) return "◇";
  if (eventType.includes("tool")) return "⚙";
  if (eventType.includes("retry") || eventType.includes("recovery")) {
    return "↻";
  }
  if (eventType.includes("completed")) return "✓";

  return "•";
}

function formatTimestamp(value: string): string {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return value;

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function formatDuration(duration: number | null): string | null {
  if (duration === null) return null;

  if (duration < 1000) return `${duration} ms`;

  return `${(duration / 1000).toFixed(2)} s`;
}

function formatStatus(status: string): string {
  const labels: Record<string, string> = {
    started: "Started",
    received: "Received",
    proposed: "Proposed",
    validated: "Validated",
    completed: "Completed",
    success: "Successful",
    failed: "Failed",
    failure: "Failed",
    rejected: "Rejected",
    pending: "Pending",
    approved: "Approved",
    waiting: "Waiting",
  };

  return labels[status] ?? status.replaceAll("_", " ");
}

export default function ActivityItem({ event }: Props) {
  const duration = formatDuration(event.duration_ms);
  const tone = getEventTone(event.event_type);

  return (
    <article className="activity-item">
      <div
        className={`activity-icon activity-icon--${tone}`}
        aria-hidden="true"
      >
        {getEventIcon(event.event_type)}
      </div>

      <div className="activity-item-content">
        <div className="activity-item-heading">
          <h3>{getEventLabel(event)}</h3>

          <time dateTime={event.created_at}>
            {formatTimestamp(event.created_at)}
          </time>
        </div>

        {event.tool_name && (
          <p className="activity-tool">
            Tool: <span>{event.tool_name}</span>
          </p>
        )}

        <div className="activity-item-meta">
          {event.event_status && (
            <span className={`activity-status activity-status--${tone}`}>
              {formatStatus(event.event_status)}
            </span>
          )}

          {duration && (
            <span className="activity-duration">
              Duration: {duration}
            </span>
          )}

          {event.conversation_id && (
            <span className="activity-reference">
              Conversation: {event.conversation_id.slice(0, 8)}
            </span>
          )}
        </div>
      </div>
    </article>
  );
}