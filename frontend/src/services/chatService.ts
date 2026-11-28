import { apiClient } from "./apiClient";

export interface ChatRequest {
  message: string;
  conversation_id?: string;
}

export interface Approval {
  id: string;
  agent_turn_id: string;
  idempotency_key: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  decision: "pending" | "approved" | "rejected";
  created_at: string;
  decided_at: string | null;
}

export interface ChatResponse {
  conversation_id: string;
  turn_id: string;
  status: "completed" | "approval_required";
  reply: string | null;
  approval: Approval | null;
}

export interface ApprovalDecisionResponse {
  approval: Approval;
  turn_id: string;
  status: "completed" | "approval_required";
  reply: string | null;
  next_approval: Approval | null;
}

export type ApprovalDecision = "approved" | "rejected";

export function sendChatMessage(
  request: ChatRequest,
): Promise<ChatResponse> {
  return apiClient.post<ChatResponse>("/api/chat", request);
}

export function getPendingApprovals(): Promise<Approval[]> {
  return apiClient.get<Approval[]>("/api/approvals/pending");
}

export function decideApproval(
  approvalId: string,
  decision: ApprovalDecision,
): Promise<ApprovalDecisionResponse> {
  return apiClient.post<ApprovalDecisionResponse>(
    `/api/approvals/${approvalId}/decision`,
    { decision },
  );
}