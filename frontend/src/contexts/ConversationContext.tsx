
import {
  createContext,
  useContext,
  useState,
  type ReactNode,
} from "react";

import { useConversations } from "../hooks/useConversations";

type ConversationHistory = ReturnType<typeof useConversations>;

interface ConversationContextValue extends ConversationHistory {
  selectedConversationId: string | null;
  selectConversation: (id: string) => void;
  clearSelectedConversation: () => void;
}

const ConversationContext =
  createContext<ConversationContextValue | null>(null);

export function ConversationProvider({
  children,
}: {
  children: ReactNode;
}) {
  const [selectedConversationId, setSelectedConversationId] =
    useState<string | null>(null);

  const history = useConversations();

  const value: ConversationContextValue = {
    ...history,
    selectedConversationId,

    selectConversation: (id) => {
      setSelectedConversationId(id);
    },

    clearSelectedConversation: () => {
      setSelectedConversationId(null);
    },
  };

  return (
    <ConversationContext.Provider value={value}>
      {children}
    </ConversationContext.Provider>
  );
}

export function useConversationContext() {
  const context = useContext(ConversationContext);

  if (!context) {
    throw new Error(
      "useConversationContext must be used inside ConversationProvider.",
    );
  }

  return context;
}
