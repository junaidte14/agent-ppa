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
  renameConversation,
  deleteConversation,
  type ConversationMessage,
  type ConversationSummary,
} from "../../services/conversationService";

import {
  sendChatMessage,
  getPendingApprovals,
  decideApproval,
  type Approval,
  type ApprovalDecision,
} from "../../services/chatService";

import type { ChatMessage as ChatMessageType } from "./chat.types";

import ChatInput from "./ChatInput";
import ChatMessage from "./ChatMessage";
import ConversationList from "./ConversationList";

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

function findConversationApproval(
  messages: ConversationMessage[],
  approvals: Approval[],
): Approval | null {
  const turnIds = new Set(
    messages
      .map((message) => message.agent_turn_id)
      .filter((id): id is string => Boolean(id)),
  );

  return (
    approvals.find(
      (approval) =>
        approval.decision === "pending" &&
        turnIds.has(approval.agent_turn_id),
    ) ?? null
  );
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

  const [isSending, setIsSending] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [totalConversations, setTotalConversations] = useState(0);
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  const [activeApproval, setActiveApproval] = useState<Approval | null>(null);

  const [isDecidingApproval, setIsDecidingApproval] = useState(false);

  const [approvalDecisionToRetry, setApprovalDecisionToRetry] = useState<ApprovalDecision | null>(null);

  // Prevent an older conversation request from replacing a newer selection.
  const conversationRequestId = useRef(0);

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

  async function handleSelectConversation(
    selectedConversationId: string,
  ) {
    if (
      isSending ||
      isLoadingConversation ||
      isDecidingApproval
    ) {
      return;
    }

    if (selectedConversationId === conversationId) return;

    const requestId = ++conversationRequestId.current;

    setIsLoadingConversation(true);
    setError(null);
    setActiveApproval(null);
    setApprovalDecisionToRetry(null);

    try {
      const conversation = await getConversation(
        selectedConversationId,
      );

      if (requestId !== conversationRequestId.current) return;

      setConversationId(conversation.id);
      setMessages(toChatMessages(conversation.messages));

      // Restore an approval that may have been pending before a refresh.
      try {
        const pendingApprovals = await getPendingApprovals();

        if (requestId !== conversationRequestId.current) return;

        const matchingApproval = findConversationApproval(
          conversation.messages,
          pendingApprovals,
        );

        setActiveApproval(matchingApproval);
      } catch (approvalError) {
        if (requestId !== conversationRequestId.current) return;

        setError(
          approvalError instanceof Error
            ? `Conversation loaded, but pending approvals could not be restored: ${approvalError.message}`
            : "Conversation loaded, but pending approvals could not be restored.",
        );
      }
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
      isDecidingApproval ||
      activeApproval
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
      setError(
        err instanceof Error
          ? err.message
          : "Something went wrong while contacting the assistant.",
      );

      await refreshConversations();
    } finally {
      setIsSending(false);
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

    setIsDecidingApproval(true);
    setError(null);

    try {
      const response = await decideApproval(
        activeApproval.id,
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

        if (response.reply?.trim()) {
          setMessages((current) => [
            ...current,
            createMessage("assistant", response.reply!),
          ]);
        }
      }

      await refreshConversations();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not process the approval decision. You can retry the same decision.",
      );
      setApprovalDecisionToRetry(decision);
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
        setError(null);
        setTotalConversations((current) =>
          Math.max(0, current - 1),
        );
        setIsLoadingConversation(false);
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
      isDecidingApproval
    ) {
      return;
    }

    conversationRequestId.current += 1;

    setMessages([]);
    setConversationId(undefined);
    setActiveApproval(null);
    setApprovalDecisionToRetry(null);
    setError(null);
    setIsLoadingConversation(false);
  }

  const chatDisabled =
    isSending ||
    isLoadingConversation ||
    isDecidingApproval ||
    activeApproval !== null;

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
                    onClick={() => void handleApprovalDecision("rejected")}
                    disabled={
                      isDecidingApproval ||
                      approvalDecisionToRetry === "approved"
                    }
                  >
                    {isDecidingApproval ? (
                      <Loader2 size={16} className="approval-spinner" />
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
                    onClick={() => void handleApprovalDecision("approved")}
                    disabled={
                      isDecidingApproval ||
                      approvalDecisionToRetry === "rejected"
                    }
                  >
                    {isDecidingApproval ? (
                      <Loader2 size={16} className="approval-spinner" />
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

            {isSending && (
              <div className="chat-typing-indicator">
                PPA Assistant is thinking...
              </div>
            )}
          </div>

          {error && (
            <div className="chat-error" role="alert">
              {error}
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