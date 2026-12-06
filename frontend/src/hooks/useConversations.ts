
import { useCallback, useEffect, useState } from "react";

import {
  getConversations,
  renameConversation,
  deleteConversation,
  type ConversationSummary,
} from "../services/conversationService";

export function useConversations() {
  const [conversations, setConversations] = useState<
    ConversationSummary[]
  >([]);

  const [isLoadingConversations, setIsLoadingConversations] =
    useState(true);

  const [historyError, setHistoryError] = useState<string | null>(
    null,
  );

  const [totalConversations, setTotalConversations] = useState(0);
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  // Initial loading and reusable refresh operation.
  const refreshConversations = useCallback(async () => {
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
  }, []);

  useEffect(() => {
    let active = true;

    async function loadInitialConversations() {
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

    void loadInitialConversations();

    return () => {
      active = false;
    };
  }, []);

  // Load the next page of conversation history.
  const loadMoreConversations = useCallback(async () => {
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
          (conversation: any) => !existingIds.has(conversation.id),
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
  }, [
    conversations.length,
    totalConversations,
    isLoadingMore,
  ]);

  // Rename a conversation.
  const renameConversationById = useCallback(
    async (
      conversationId: string,
      title: string,
    ): Promise<boolean> => {
      setHistoryError(null);

      try {
        const updatedConversation = await renameConversation(
          conversationId,
          title,
        );

        setConversations((current) =>
          current
            .map((conversation) =>
              conversation.id === conversationId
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
    },
    [],
  );

  // Delete a conversation.
  const deleteConversationById = useCallback(
    async (conversationId: string): Promise<boolean> => {
      setHistoryError(null);

      try {
        await deleteConversation(conversationId);

        setConversations((current) =>
          current.filter(
            (conversation) => conversation.id !== conversationId,
          ),
        );

        setTotalConversations((current) =>
          Math.max(0, current - 1),
        );

        return true;
      } catch (err) {
        setHistoryError(
          err instanceof Error
            ? err.message
            : "Could not delete the conversation.",
        );

        return false;
      }
    },
    [],
  );

  return {
    conversations,
    isLoadingConversations,
    historyError,
    totalConversations,
    isLoadingMore,

    refreshConversations,
    loadMoreConversations,
    renameConversationById,
    deleteConversationById,
  };
}
