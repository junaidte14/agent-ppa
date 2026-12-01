
import type { AgentEvent } from "../../services/activityService";
import ActivityItem from "./ActivityItem";

interface Props {
  events: AgentEvent[];
}

export default function ActivityTimeline({ events }: Props) {
  if (events.length === 0) {
    return (
      <div className="activity-empty">
        <div className="activity-empty-icon">◷</div>
        <h3>No activity yet</h3>
        <p>
          Agent execution events will appear here when you start
          interacting with your assistant.
        </p>
      </div>
    );
  }

  return (
    <div className="activity-timeline">
      {events.map((event) => (
        <ActivityItem
          key={event.event_id}
          event={event}
        />
      ))}
    </div>
  );
}
