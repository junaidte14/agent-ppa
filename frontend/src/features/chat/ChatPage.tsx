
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
  recoverConversation,
  retryConversation,
  type ConversationMessage,
  type ConversationRecoveryResponse,
} from "../../services/conversationService";

import {
  sendChatMessage,
  decideApproval,
  type Approval,
  type ApprovalDecision,
} from "../../services/chatService";

import { useConversationContext } from "../../contexts/ConversationContext";

import type { ChatMessage as ChatMessageType } from "./chat.types";

import ChatInput from "./ChatInput";
import ChatMessage from "./ChatMessage";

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
        message.role === "user" ||
        message.role === "assistant",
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
    .filter(
      (message) => message.content.trim().length > 0,
    );
}

function getRateLimitConversationId(
  error: ApiError,
): string | null {
  const body = error.responseBody;

  if (!body || typeof body !== "object") {
    return null;
  }

  const detail = (
    body as Record<string, unknown>
  ).detail;

  if (!detail || typeof detail !== "object") {
    return null;
  }

  const conversationId = (
    detail as Record<string, unknown>
  ).conversation_id;

  return typeof conversationId === "string"
    ? conversationId
    : null;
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
  const [isLoadingConversation, setIsLoadingConversation] = useState(false);
  const [isRecoveringTurn, setIsRecoveringTurn] = useState(false);
  const [isRetryingTurn, setIsRetryingTurn] = useState(false);
  const [isWaitingForRetry, setIsWaitingForRetry] = useState(false);
  const [retryAfterAt, setRetryAfterAt] = useState<string | null>(null);
  const [isRetryDeadlineReached, setIsRetryDeadlineReached] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeApproval, setActiveApproval] = useState<Approval | null>(null);
  const [isDecidingApproval, setIsDecidingApproval] = useState(false);
  const [
    approvalDecisionToRetry,
    setApprovalDecisionToRetry,
  ] = useState<ApprovalDecision | null>(null);
  const {
    selectedConversationId,
    selectConversation,
    clearSelectedConversation,
    refreshConversations,
  } = useConversationContext();
  const conversationRequestId = useRef(0);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isWaitingForRetry) {
      setIsRetryDeadlineReached(false);
      return;
    }

    if (!retryAfterAt) {
      setIsRetryDeadlineReached(false);
      return;
    }

    const deadline = new Date(retryAfterAt).getTime();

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

  // Automatically scroll to the latest message or status indicator.
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({
      behavior: isLoadingConversation ? "instant" : "smooth",
      block: "end",
    });
  }, [
    messages,
    isLoadingConversation,
    isSending,
    isRecoveringTurn,
    isRetryingTurn,
    isWaitingForRetry,
    activeApproval,
  ]);

  async function refreshTranscript(
    selectedId: string,
    requestId?: number,
  ) {
    const conversation = await getConversation(selectedId);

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

  async function recoverSelectedConversation(
    selectedId: string,
    requestId: number,
  ) {
    setIsRecoveringTurn(true);

    try {
      const recovery = await recoverConversation(selectedId);

      if (requestId !== conversationRequestId.current) {
        return;
      }

      applyRecoveryResult(recovery);

      await refreshTranscript(selectedId, requestId);

      if (requestId !== conversationRequestId.current) {
        return;
      }

      setApprovalDecisionToRetry(null);
      setError(null);
    } catch (err) {
      if (requestId !== conversationRequestId.current) {
        return;
      }

      if (err instanceof ApiError && err.isRateLimited) {
        setIsWaitingForRetry(true);

        setRetryAfterAt(
          calculateRetryDeadline(err.retryAfterSeconds),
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
    selectedId: string,
  ) {
    if (
      isSending ||
      isLoadingConversation ||
      isRecoveringTurn ||
      isRetryingTurn ||
      isDecidingApproval
    ) {
      // Restore the currently loaded conversation in the Sidebar.
      if (conversationId) {
        selectConversation(conversationId);
      } else {
        clearSelectedConversation();
      }

      setError(
        "Please wait until the current agent operation finishes before switching conversations.",
      );

      return;
    }

    if (selectedId === conversationId) {
      return;
    }

    const requestId = ++conversationRequestId.current;

    setIsLoadingConversation(true);
    setError(null);
    setIsWaitingForRetry(false);
    setRetryAfterAt(null);
    setActiveApproval(null);
    setApprovalDecisionToRetry(null);

    try {
      const conversation = await getConversation(selectedId);

      if (requestId !== conversationRequestId.current) {
        return;
      }

      setConversationId(conversation.id);
      setMessages(toChatMessages(conversation.messages));

      await recoverSelectedConversation(
        selectedId,
        requestId,
      );
    } catch (err) {
      if (requestId === conversationRequestId.current) {
        setError(
          err instanceof Error
            ? err.message
            : "Could not load this conversation.",
        );

        // Restore the previously loaded selection.
        if (conversationId) {
          selectConversation(conversationId);
        } else {
          clearSelectedConversation();
        }
      }
    } finally {
      if (requestId === conversationRequestId.current) {
        setIsLoadingConversation(false);
      }
    }
  }

  // Sidebar selection drives conversation loading.
  useEffect(() => {
    if (selectedConversationId) {
      if (selectedConversationId !== conversationId) {
        void handleSelectConversation(selectedConversationId);
      }

      return;
    }

    // A cleared selection means the user wants a new chat.
    if (conversationId) {
      resetChatState();
    }

    // Selection changes are the trigger for this effect.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedConversationId]);

  function resetChatState() {
    conversationRequestId.current += 1;

    setMessages([]);
    setConversationId(undefined);

    setActiveApproval(null);
    setApprovalDecisionToRetry(null);

    setIsWaitingForRetry(false);
    setRetryAfterAt(null);
    setIsRetryDeadlineReached(false);

    setError(null);

    setIsLoadingConversation(false);
    setIsRecoveringTurn(false);
    setIsRetryingTurn(false);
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

    resetChatState();
    clearSelectedConversation();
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
      selectConversation(response.conversation_id);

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
        const preservedConversationId =
          getRateLimitConversationId(err) ?? conversationId;

        if (preservedConversationId) {
          setConversationId(preservedConversationId);
          selectConversation(preservedConversationId);

          setIsWaitingForRetry(true);

          setRetryAfterAt(
            calculateRetryDeadline(err.retryAfterSeconds),
          );

          try {
            await refreshTranscript(preservedConversationId);
          } catch {
            // Keep the optimistic message if transcript
            // retrieval temporarily fails.
          }
        } else {
          setError(
            "The provider rate-limited the request, but the server did not return a conversation ID. Refresh your conversation history to locate the preserved turn.",
          );
        }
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

    const selectedId = conversationId;
    const requestId = conversationRequestId.current;

    setIsRetryingTurn(true);
    setError(null);

    try {
      const response = await retryConversation(selectedId);

      if (requestId !== conversationRequestId.current) {
        return;
      }

      applyRecoveryResult(response);

      await refreshTranscript(selectedId, requestId);

      if (requestId !== conversationRequestId.current) {
        return;
      }

      setApprovalDecisionToRetry(null);
      setError(null);

      await refreshConversations();
    } catch (err) {
      if (requestId !== conversationRequestId.current) {
        return;
      }

      if (err instanceof ApiError && err.isRateLimited) {
        setIsWaitingForRetry(true);

        setRetryAfterAt(
          calculateRetryDeadline(err.retryAfterSeconds),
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
    if (!activeApproval || isDecidingApproval) {
      return;
    }

    if (
      approvalDecisionToRetry !== null &&
      approvalDecisionToRetry !== decision
    ) {
      return;
    }

    const decidedApproval = activeApproval;
    const selectedId = conversationId;

    setIsDecidingApproval(true);
    setError(null);

    try {
      const response = await decideApproval(
        decidedApproval.id,
        decision,
      );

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

      if (selectedId) {
        try {
          const updatedConversation =
            await getConversation(selectedId);

          if (selectedId === conversationId) {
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
        setActiveApproval(null);
        setApprovalDecisionToRetry(null);
        setIsWaitingForRetry(true);

        setRetryAfterAt(
          calculateRetryDeadline(err.retryAfterSeconds),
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
          <p>
            Work with your Personal Productivity Assistant.
          </p>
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

            {isSending && (
              <div className="chat-typing-indicator">
                <Loader2
                  size={16}
                  className="approval-spinner"
                />

                <span>Thinking...</span>
                <span className="chat-thinking-description">
                  Working on your request
                </span>
              </div>
            )}

            {isRecoveringTurn && (
              <div className="chat-typing-indicator">
                <Loader2
                  size={15}
                  className="approval-spinner"
                />
                Recovering your previous agent turn...
              </div>
            )}

            {isRetryingTurn && (
              <div className="chat-typing-indicator">
                <Loader2
                  size={15}
                  className="approval-spinner"
                />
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
                    <h3>Provider rate limit</h3>

                    <p>
                      {!formattedRetryDeadline
                        ? "Your saved turn is safe. Waiting for the server to provide a retry time."
                        : isRetryDeadlineReached
                          ? "Retry is available now. Your saved turn is ready to resume."
                          : `Your saved turn is safe. Retry becomes available at ${formattedRetryDeadline}.`}
                    </p>
                  </div>
                </div>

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
                    {isRetryingTurn && (
                      <Loader2
                        size={16}
                        className="approval-spinner"
                      />
                    )}

                    {isRetryingTurn
                      ? "Resuming..."
                      : isRetryDeadlineReached
                        ? "Resume saved turn"
                        : "Waiting for retry time"}
                  </button>
                </div>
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
            <div ref={messagesEndRef} />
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
