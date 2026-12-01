
import { apiClient } from "./apiClient";

export interface AgentEvent {
  id: string;
  event_id: string;
  agent_turn_id: string | null;
  conversation_id: string | null;
  event_type: string;
  event_status: string | null;
  tool_name: string | null;
  tool_call_id: string | null;
  event_data: Record<string, unknown>;
  duration_ms: number | null;
  created_at: string;
}

export interface ActivityListResponse {
  events: AgentEvent[];
  total: number;
  limit: number;
  offset: number;
}

export function getRecentActivity(
  limit = 50,
  offset = 0,
): Promise<ActivityListResponse> {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  return apiClient.get(
    `/api/activity?${params.toString()}`,
  );
}
