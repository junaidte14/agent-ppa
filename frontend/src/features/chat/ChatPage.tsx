
import { useEffect, useRef, useState } from "react";
import {
  MessageSquare,
  Plus,
  ShieldAlert,
  Check,
  X,
  Loader2,
} from "lucide-react";

import {
  getConversation,
  getConversations,
  recoverConversation,
  retryConversation,
  renameConversation,
  deleteConversation,
  type ConversationMessage,
  type ConversationSummary,
  type ConversationRecoveryResponse,
} from "../../services/conversationService";

import {
  sendChatMessage,
  decideApproval,
  type Approval,
  type ApprovalDecision,
} from "../../services/chatService";

import type { ChatMessage as ChatMessageType } from "./chat.types";

import ChatInput from "./ChatInput";
import ChatMessage from "./ChatMessage";
import ConversationList from "./ConversationList";
import { ApiError } from "../../services/apiClient";

function createMessage(
  role: ChatMessageType["role"],
  content: string,
): ChatMessageType {
  return {
    id: crypto.randomUUID(),
    role,
    content,
  };
}

function toChatMessages(
  conversationMessages: ConversationMessage[],
): ChatMessageType[] {
  return [...conversationMessages]
    .sort((a, b) => a.message_order - b.message_order)
    .filter(
      (message) =>
        message.role === "user" || message.role === "assistant",
    )
    .map((message) => {
      const storedContent = message.message_data.content;

      const content =
        typeof message.content === "string"
          ? message.content
          : typeof storedContent === "string"
            ? storedContent
            : "";

      return {
        id: message.id,
        role: message.role as ChatMessageType["role"],
        content,
      };
    })
    .filter((message) => message.content.trim().length > 0);
}

/**
 * Extracts structured information from FastAPI's HTTP 429 response.
 *
 * Expected response:
 * {
 *   "detail": {
 *     "message": "...",
 *     "turn_id": "...",
 *     "conversation_id": "..."
 *   }
 * }
 */
function getRateLimitDetails(error: ApiError): {
  conversationId: string | null;
  turnId: string | null;
  message: string | null;
} {
  const body = error.responseBody;

  if (!body || typeof body !== "object") {
    return {
      conversationId: null,
      turnId: null,
      message: null,
    };
  }

  const detail = (body as Record<string, unknown>).detail;

  if (!detail || typeof detail !== "object") {
    return {
      conversationId: null,
      turnId: null,
      message: null,
    };
  }

  const data = detail as Record<string, unknown>;

  return {
    conversationId:
      typeof data.conversation_id === "string"
        ? data.conversation_id
        : null,
    turnId:
      typeof data.turn_id === "string"
        ? data.turn_id
        : null,
    message:
      typeof data.message === "string"
        ? data.message
        : null,
  };
}

function calculateRetryDeadline(
  retryAfterSeconds: number | null,
): string | null {
  if (
    retryAfterSeconds === null ||
    !Number.isFinite(retryAfterSeconds) ||
    retryAfterSeconds <= 0
  ) {
    return null;
  }

  return new Date(
    Date.now() + retryAfterSeconds * 1000,
  ).toISOString();
}

function formatRetryDeadline(
  retryAfterAt: string | null,
): string | null {
  if (!retryAfterAt) {
    return null;
  }

  const deadline = new Date(retryAfterAt);

  if (!Number.isFinite(deadline.getTime())) {
    return null;
  }

  return deadline.toLocaleString();
}

export default function ChatPage() {
  const [messages, setMessages] = useState<ChatMessageType[]>([]);
  const [conversationId, setConversationId] = useState<string>();

  const [conversations, setConversations] = useState<
    ConversationSummary[]
  >([]);

  const [isLoadingConversations, setIsLoadingConversations] =
    useState(true);

  const [isLoadingConversation, setIsLoadingConversation] =
    useState(false);

  const [isRecoveringTurn, setIsRecoveringTurn] = useState(false);
  const [isRetryingTurn, setIsRetryingTurn] = useState(false);

  const [isWaitingForRetry, setIsWaitingForRetry] = useState(false);
  const [retryAfterAt, setRetryAfterAt] = useState<string | null>(
    null,
  );

  const [isRetryDeadlineReached, setIsRetryDeadlineReached] = useState(false);

  const [isSending, setIsSending] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [totalConversations, setTotalConversations] = useState(0);
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  const [activeApproval, setActiveApproval] = useState<Approval | null>(
    null,
  );

  const [isDecidingApproval, setIsDecidingApproval] = useState(false);

  const [approvalDecisionToRetry, setApprovalDecisionToRetry] =
    useState<ApprovalDecision | null>(null);

  // Prevent an older conversation request from replacing a newer selection.
  const conversationRequestId = useRef(0);

  useEffect(() => {
    if (!isWaitingForRetry) {
      setIsRetryDeadlineReached(false);
      return;
    }

    // No known deadline means we cannot safely enable retry.
    if (!retryAfterAt) {
      setIsRetryDeadlineReached(false);
      return;
    }

    const deadline = new Date(retryAfterAt).getTime();

    // An invalid deadline must not enable retry.
    if (!Number.isFinite(deadline)) {
      setIsRetryDeadlineReached(false);
      return;
    }

    const remainingTime = deadline - Date.now();

    if (remainingTime <= 0) {
      setIsRetryDeadlineReached(true);
      return;
    }

    setIsRetryDeadlineReached(false);

    const timeoutId = window.setTimeout(() => {
      setIsRetryDeadlineReached(true);
    }, remainingTime);

    return () => {
      window.clearTimeout(timeoutId);
    };
  }, [isWaitingForRetry, retryAfterAt]);

  async function refreshConversations() {
    try {
      const result = await getConversations(20, 0);

      setConversations(result.items);
      setTotalConversations(result.total);
      setHistoryError(null);
    } catch (err) {
      setHistoryError(
        err instanceof Error
          ? err.message
          : "Could not load conversation history.",
      );
    }
  }

  async function refreshTranscript(
    selectedConversationId: string,
    requestId?: number,
  ) {
    const conversation = await getConversation(
      selectedConversationId,
    );

    if (
      requestId !== undefined &&
      requestId !== conversationRequestId.current
    ) {
      return;
    }

    setMessages(toChatMessages(conversation.messages));
  }

  function applyRecoveryResult(
    recovery: ConversationRecoveryResponse,
  ) {
    switch (recovery.status) {
      case "waiting_for_retry":
        setIsWaitingForRetry(true);
        setRetryAfterAt(recovery.retry_after_at);
        setActiveApproval(null);
        break;

      case "approval_required":
        if (!recovery.approval) {
          throw new Error(
            "The backend reports that approval is required, but returned no approval details.",
          );
        }

        setIsWaitingForRetry(false);
        setRetryAfterAt(null);
        setActiveApproval(recovery.approval);
        break;

      case "completed":
      case "no_active_turn":
        setIsWaitingForRetry(false);
        setRetryAfterAt(null);
        setActiveApproval(null);
        break;
    }
  }

  useEffect(() => {
    let active = true;

    async function loadConversations() {
      try {
        const result = await getConversations(20, 0);

        if (!active) return;

        setConversations(result.items);
        setTotalConversations(result.total);
        setHistoryError(null);
      } catch (err) {
        if (!active) return;

        setHistoryError(
          err instanceof Error
            ? err.message
            : "Could not load conversation history.",
        );
      } finally {
        if (active) {
          setIsLoadingConversations(false);
        }
      }
    }

    void loadConversations();

    return () => {
      active = false;
    };
  }, []);

  async function handleLoadMoreConversations() {
    if (
      isLoadingMore ||
      conversations.length >= totalConversations
    ) {
      return;
    }

    setIsLoadingMore(true);
    setHistoryError(null);

    try {
      const result = await getConversations(
        20,
        conversations.length,
      );

      setConversations((current) => {
        const existingIds = new Set(
          current.map((conversation) => conversation.id),
        );

        const newItems = result.items.filter(
          (conversation) => !existingIds.has(conversation.id),
        );

        return [...current, ...newItems];
      });

      setTotalConversations(result.total);
    } catch (err) {
      setHistoryError(
        err instanceof Error
          ? err.message
          : "Could not load more conversations.",
      );
    } finally {
      setIsLoadingMore(false);
    }
  }

  async function recoverSelectedConversation(
    selectedConversationId: string,
    requestId: number,
  ) {
    setIsRecoveringTurn(true);

    try {
      const recovery = await recoverConversation(
        selectedConversationId,
      );

      if (requestId !== conversationRequestId.current) return;

      applyRecoveryResult(recovery);

      // Recovery may have persisted additional messages.
      await refreshTranscript(selectedConversationId, requestId);

      if (requestId !== conversationRequestId.current) return;

      setApprovalDecisionToRetry(null);
      setError(null);
    } catch (err) {
      if (requestId !== conversationRequestId.current) return;

      if (err instanceof ApiError && err.isRateLimited) {
        // Recovery encountered another provider rate limit.
        // The backend preserves the turn in waiting_for_retry.
        setIsWaitingForRetry(true);
        setRetryAfterAt(
          calculateRetryDeadline(err.retryAfterSeconds),
        );

        setError(
          "The agent turn has been preserved, but the provider is still rate-limiting requests.",
        );
      } else {
        setError(
          err instanceof Error
            ? `Conversation loaded, but agent recovery failed: ${err.message}`
            : "Conversation loaded, but agent recovery failed.",
        );
      }
    } finally {
      if (requestId === conversationRequestId.current) {
        setIsRecoveringTurn(false);
      }
    }
  }

  async function handleSelectConversation(
    selectedConversationId: string,
  ) {
    if (
      isSending ||
      isLoadingConversation ||
      isRecoveringTurn ||
      isRetryingTurn ||
      isDecidingApproval
    ) {
      return;
    }

    if (selectedConversationId === conversationId) return;

    const requestId = ++conversationRequestId.current;

    setIsLoadingConversation(true);
    setError(null);
    setIsWaitingForRetry(false);
    setRetryAfterAt(null);
    setActiveApproval(null);
    setApprovalDecisionToRetry(null);

    try {
      const conversation = await getConversation(
        selectedConversationId,
      );

      if (requestId !== conversationRequestId.current) return;

      setConversationId(conversation.id);
      setMessages(toChatMessages(conversation.messages));

      // The recovery endpoint inspects persisted state.
      // A waiting_for_retry turn is not automatically retried.
      await recoverSelectedConversation(
        selectedConversationId,
        requestId,
      );
    } catch (err) {
      if (requestId === conversationRequestId.current) {
        setError(
          err instanceof Error
            ? err.message
            : "Could not load this conversation.",
        );
      }
    } finally {
      if (requestId === conversationRequestId.current) {
        setIsLoadingConversation(false);
      }
    }
  }

  async function handleSend(message: string) {
    if (
      isSending ||
      isLoadingConversation ||
      isRecoveringTurn ||
      isRetryingTurn ||
      isDecidingApproval ||
      activeApproval ||
      isWaitingForRetry
    ) {
      return;
    }

    setError(null);

    setMessages((current) => [
      ...current,
      createMessage("user", message),
    ]);

    setIsSending(true);

    try {
      const response = await sendChatMessage({
        message,
        ...(conversationId
          ? { conversation_id: conversationId }
          : {}),
      });

      setConversationId(response.conversation_id);

      if (response.status === "approval_required") {
        if (!response.approval) {
          throw new Error(
            "The assistant requested approval, but the API returned no approval details.",
          );
        }

        setActiveApproval(response.approval);
      } else if (response.reply?.trim()) {
        setMessages((current) => [
          ...current,
          createMessage("assistant", response.reply!),
        ]);
      }

      await refreshConversations();
    } catch (err) {
      if (err instanceof ApiError && err.isRateLimited) {
        const details = getRateLimitDetails(err);

        // For a first message, the server created the conversation
        // before the provider rate limit occurred. Recover its ID
        // from the structured 429 response.
        const preservedConversationId =
          details.conversationId ?? conversationId;

        if (preservedConversationId) {
          setConversationId(preservedConversationId);

          setIsWaitingForRetry(true);
          setRetryAfterAt(
            calculateRetryDeadline(err.retryAfterSeconds),
          );

          // Replace optimistic messages with the authoritative
          // persisted transcript. This avoids duplicate user messages.
          try {
            await refreshTranscript(preservedConversationId);
          } catch {
            // Keep the optimistic message visible if transcript
            // retrieval temporarily fails.
          }
        } else {
          setError(
            "The provider rate-limited the request, but the server did not return a conversation ID. Refresh your conversation history to locate the preserved turn.",
          );
        }

        const retryMessage =
          err.retryAfterSeconds !== null
            ? ` Try again in approximately ${err.retryAfterSeconds} seconds.`
            : "";

        setError(
          `${details.message ?? "The AI provider is temporarily rate-limiting requests. Your conversation has been preserved."}${retryMessage}`,
        );
      } else {
        setError(
          err instanceof Error
            ? err.message
            : "Something went wrong while contacting the assistant.",
        );
      }

      await refreshConversations();
    } finally {
      setIsSending(false);
    }
  }

  async function handleRetryTurn() {
    if (
      !conversationId ||
      !isWaitingForRetry ||
      isRetryingTurn ||
      isRecoveringTurn ||
      !isRetryDeadlineReached
    ) {
      return;
    }

    const selectedConversationId = conversationId;
    const requestId = conversationRequestId.current;

    setIsRetryingTurn(true);
    setError(null);

    try {
      const response = await retryConversation(
        selectedConversationId,
      );

      if (requestId !== conversationRequestId.current) return;

      applyRecoveryResult(response);

      await refreshTranscript(
        selectedConversationId,
        requestId,
      );

      if (requestId !== conversationRequestId.current) return;

      setApprovalDecisionToRetry(null);
      setError(null);

      await refreshConversations();
    } catch (err) {
      if (requestId !== conversationRequestId.current) return;

      if (err instanceof ApiError && err.isRateLimited) {
        // The backend has preserved the waiting_for_retry state.
        setIsWaitingForRetry(true);
        setRetryAfterAt(
          calculateRetryDeadline(err.retryAfterSeconds),
        );

        const retryMessage =
          err.retryAfterSeconds !== null
            ? ` Try again in approximately ${err.retryAfterSeconds} seconds.`
            : "";

        setError(
          `The provider is still rate-limiting requests.${retryMessage}`,
        );
      } else {
        setError(
          err instanceof Error
            ? err.message
            : "Could not retry the agent turn.",
        );
      }

      await refreshConversations();
    } finally {
      if (requestId === conversationRequestId.current) {
        setIsRetryingTurn(false);
      }
    }
  }

  async function handleApprovalDecision(
    decision: ApprovalDecision,
  ) {
    if (!activeApproval || isDecidingApproval) return;

    if (
      approvalDecisionToRetry !== null &&
      approvalDecisionToRetry !== decision
    ) {
      return;
    }

    const decidedApproval = activeApproval;
    const selectedConversationId = conversationId;

    setIsDecidingApproval(true);
    setError(null);

    try {
      const response = await decideApproval(
        decidedApproval.id,
        decision,
      );

      // The decision has been accepted by the backend.
      // Do not allow the opposite decision to be submitted.
      setApprovalDecisionToRetry(null);

      if (response.status === "approval_required") {
        if (!response.next_approval) {
          throw new Error(
            "The agent is waiting for another approval, but no approval details were returned.",
          );
        }

        setActiveApproval(response.next_approval);
      } else {
        setActiveApproval(null);
      }

      if (selectedConversationId) {
        try {
          const updatedConversation = await getConversation(
            selectedConversationId,
          );

          if (
            selectedConversationId === conversationId
          ) {
            setMessages(
              toChatMessages(updatedConversation.messages),
            );
          }
        } catch (refreshError) {
          setError(
            refreshError instanceof Error
              ? `The decision was processed, but the conversation could not be refreshed: ${refreshError.message}`
              : "The decision was processed, but the conversation could not be refreshed.",
          );
        }
      }

      await refreshConversations();
    } catch (err) {
      if (err instanceof ApiError && err.isRateLimited) {
        // The approval decision may already be persisted.
        // The agent turn is now waiting for a provider retry.
        setActiveApproval(null);
        setApprovalDecisionToRetry(null);
        setIsWaitingForRetry(true);
        setRetryAfterAt(
          calculateRetryDeadline(err.retryAfterSeconds),
        );

        const retryMessage =
          err.retryAfterSeconds !== null
            ? ` Try again in approximately ${err.retryAfterSeconds} seconds.`
            : "";

        setError(
          `Your approval decision was saved, but the assistant could not resume because the provider is rate-limiting requests.${retryMessage}`,
        );
      } else {
        setError(
          err instanceof Error
            ? err.message
            : "Could not process the approval decision. You can retry the same decision.",
        );

        setApprovalDecisionToRetry(decision);
      }

      await refreshConversations();
    } finally {
      setIsDecidingApproval(false);
    }
  }

  async function handleDeleteConversation(
    deletedId: string,
  ): Promise<boolean> {
    if (
      isSending ||
      isLoadingConversation ||
      isRecoveringTurn ||
      isRetryingTurn ||
      isDecidingApproval
    ) {
      return false;
    }

    setHistoryError(null);

    try {
      await deleteConversation(deletedId);

      setConversations((current) =>
        current.filter(
          (conversation) => conversation.id !== deletedId,
        ),
      );

      if (deletedId === conversationId) {
        conversationRequestId.current += 1;

        setConversationId(undefined);
        setMessages([]);
        setActiveApproval(null);
        setApprovalDecisionToRetry(null);
        setIsWaitingForRetry(false);
        setRetryAfterAt(null);
        setError(null);
        setTotalConversations((current) =>
          Math.max(0, current - 1),
        );
        setIsLoadingConversation(false);
        setIsRecoveringTurn(false);
        setIsRetryingTurn(false);
      }

      return true;
    } catch (err) {
      setHistoryError(
        err instanceof Error
          ? err.message
          : "Could not delete the conversation.",
      );

      return false;
    }
  }

  async function handleRenameConversation(
    selectedConversationId: string,
    title: string,
  ): Promise<boolean> {
    setHistoryError(null);

    try {
      const updatedConversation = await renameConversation(
        selectedConversationId,
        title,
      );

      setConversations((current) =>
        current
          .map((conversation) =>
            conversation.id === selectedConversationId
              ? updatedConversation
              : conversation,
          )
          .sort(
            (a, b) =>
              new Date(b.updated_at).getTime() -
              new Date(a.updated_at).getTime(),
          ),
      );

      return true;
    } catch (err) {
      setHistoryError(
        err instanceof Error
          ? err.message
          : "Could not rename the conversation.",
      );

      return false;
    }
  }

  function startNewConversation() {
    if (
      isSending ||
      isLoadingConversation ||
      isRecoveringTurn ||
      isRetryingTurn ||
      isDecidingApproval
    ) {
      return;
    }

    conversationRequestId.current += 1;

    setMessages([]);
    setConversationId(undefined);
    setActiveApproval(null);
    setApprovalDecisionToRetry(null);
    setIsWaitingForRetry(false);
    setRetryAfterAt(null);
    setError(null);
    setIsLoadingConversation(false);
    setIsRecoveringTurn(false);
    setIsRetryingTurn(false);
  }

  const chatDisabled =
    isSending ||
    isLoadingConversation ||
    isRecoveringTurn ||
    isRetryingTurn ||
    isDecidingApproval ||
    activeApproval !== null ||
    isWaitingForRetry;

  const formattedRetryDeadline =
    formatRetryDeadline(retryAfterAt);

  return (
    <section className="chat-page">
      <header className="chat-header">
        <div>
          <h1>Chat</h1>
          <p>Work with your Personal Productivity Assistant.</p>
        </div>

        <button
          className="chat-new-button"
          onClick={startNewConversation}
          disabled={
            isSending ||
            isLoadingConversation ||
            isRecoveringTurn ||
            isRetryingTurn ||
            isDecidingApproval
          }
        >
          <Plus size={17} />
          New conversation
        </button>
      </header>

      <div className="chat-workspace">
        <ConversationList
          conversations={conversations}
          activeConversationId={conversationId}
          isLoading={isLoadingConversations}
          error={historyError}
          onSelect={handleSelectConversation}
          onRename={handleRenameConversation}
          onDelete={handleDeleteConversation}
          totalConversations={totalConversations}
          isLoadingMore={isLoadingMore}
          onLoadMore={handleLoadMoreConversations}
        />

        <div className="chat-panel">
          <div className="chat-messages">
            {isLoadingConversation ? (
              <div className="chat-empty-state">
                <p>Loading conversation...</p>
              </div>
            ) : messages.length === 0 ? (
              <div className="chat-empty-state">
                <div className="chat-empty-icon">
                  <MessageSquare size={27} />
                </div>

                <h2>How can I help you?</h2>

                <p>
                  Ask a question, analyze text, or work with your notes.
                </p>
              </div>
            ) : (
              messages.map((message) => (
                <ChatMessage
                  key={message.id}
                  message={message}
                />
              ))
            )}

            {isRecoveringTurn && (
              <div className="chat-typing-indicator">
                <Loader2 size={15} className="approval-spinner" />
                Recovering your previous agent turn...
              </div>
            )}

            {isRetryingTurn && (
              <div className="chat-typing-indicator">
                <Loader2 size={15} className="approval-spinner" />
                Retrying your agent turn...
              </div>
            )}

            {isWaitingForRetry && (
              <div className="approval-card">
                <div className="approval-card-header">
                  <div className="approval-icon">
                    <ShieldAlert size={20} />
                  </div>

                  <div>
                    <h3>Assistant waiting to retry</h3>
                    <p>
                      The previous agent turn was preserved, but the
                      AI provider temporarily rate-limited the request.
                    </p>
                  </div>
                </div>

                {formattedRetryDeadline ? (
                  <p className="approval-warning">
                    The server's retry deadline is{" "}
                    <strong>{formattedRetryDeadline}</strong>.
                  </p>
                ) : (
                  <p className="approval-warning">
                    Waiting for a retry deadline from the server.
                    Retry will become available when the deadline is known.
                  </p>
                )}

                <div className="approval-actions">
                  <button
                    type="button"
                    className="approval-approve-button"
                    onClick={() => void handleRetryTurn()}
                    disabled={
                      isRetryingTurn ||
                      isRecoveringTurn ||
                      !isRetryDeadlineReached
                    }
                  >
                    {isRetryingTurn ? (
                      <Loader2
                        size={16}
                        className="approval-spinner"
                      />
                    ) : null}

                    {isRetryDeadlineReached
                      ? "Retry assistant turn"
                      : "Waiting for retry deadline"}
                  </button>
                </div>

                <p className="approval-processing">
                  Retrying resumes the saved agent turn. It does not
                  submit your original message as a new conversation.
                </p>
              </div>
            )}

            {activeApproval && (
              <div className="approval-card">
                <div className="approval-card-header">
                  <div className="approval-icon">
                    <ShieldAlert size={20} />
                  </div>

                  <div>
                    <h3>Approval required</h3>
                    <p>
                      The assistant wants to execute an action that
                      requires your permission.
                    </p>
                  </div>
                </div>

                <div className="approval-tool">
                  <span className="approval-label">
                    Requested tool
                  </span>

                  <code>{activeApproval.tool_name}</code>
                </div>

                <div className="approval-arguments">
                  <span className="approval-label">
                    Validated arguments
                  </span>

                  <pre>
                    {JSON.stringify(
                      activeApproval.arguments,
                      null,
                      2,
                    )}
                  </pre>
                </div>

                <div className="approval-warning">
                  Review the action and its arguments before deciding.
                  Approval allows the backend to execute this action.
                </div>

                <div className="approval-actions">
                  <button
                    type="button"
                    className="approval-reject-button"
                    onClick={() =>
                      void handleApprovalDecision("rejected")
                    }
                    disabled={
                      isDecidingApproval ||
                      approvalDecisionToRetry === "approved"
                    }
                  >
                    {isDecidingApproval ? (
                      <Loader2
                        size={16}
                        className="approval-spinner"
                      />
                    ) : (
                      <X size={16} />
                    )}

                    {approvalDecisionToRetry === "rejected"
                      ? "Retry rejection"
                      : "Reject"}
                  </button>

                  <button
                    type="button"
                    className="approval-approve-button"
                    onClick={() =>
                      void handleApprovalDecision("approved")
                    }
                    disabled={
                      isDecidingApproval ||
                      approvalDecisionToRetry === "rejected"
                    }
                  >
                    {isDecidingApproval ? (
                      <Loader2
                        size={16}
                        className="approval-spinner"
                      />
                    ) : (
                      <Check size={16} />
                    )}

                    {approvalDecisionToRetry === "approved"
                      ? "Retry approval"
                      : "Approve and execute"}
                  </button>
                </div>

                {isDecidingApproval && (
                  <p className="approval-processing">
                    Saving your decision and resuming the assistant...
                  </p>
                )}
              </div>
            )}
          </div>

          {error && (
            <div className="chat-error" role="alert">
              <p>{error}</p>
            </div>
          )}

          <div className="chat-composer">
            {activeApproval && (
              <p className="approval-composer-notice">
                Resolve the pending approval before sending another
                message in this conversation.
              </p>
            )}

            {isWaitingForRetry && (
              <p className="approval-composer-notice">
                Retry or resolve the preserved agent turn before
                sending another message in this conversation.
              </p>
            )}

            <ChatInput
              onSend={handleSend}
              disabled={chatDisabled}
            />

            <p className="chat-disclaimer">
              The assistant can make mistakes. Verify important actions.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
