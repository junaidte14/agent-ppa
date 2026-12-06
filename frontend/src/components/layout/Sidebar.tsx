
import {
  BrainCircuit,
  ChevronDown,
  Settings,
  X,
} from "lucide-react";

import { navigation, navigationSections } from "../../app/navigation";
import type { Navigate, Page } from "../../types/navigation";

import ConversationList from "../../features/chat/ConversationList";
import { useConversationContext } from "../../contexts/ConversationContext";

interface SidebarProps {
  activePage: Page;
  navigate: Navigate;
  sidebarOpen: boolean;
  closeSidebar: () => void;
}

export default function Sidebar({
  activePage,
  navigate,
  sidebarOpen,
  closeSidebar,
}: SidebarProps) {
  const {
    conversations,
    selectedConversationId,
    isLoadingConversations,
    historyError,
    totalConversations,
    isLoadingMore,
    selectConversation,
    clearSelectedConversation,
    loadMoreConversations,
    renameConversationById,
    deleteConversationById,
  } = useConversationContext();

  function handleSelectConversation(id: string) {
    selectConversation(id);
    navigate("Chat");
  }

  async function handleDeleteConversation(
    id: string,
  ): Promise<boolean> {
    const succeeded = await deleteConversationById(id);

    if (
      succeeded &&
      selectedConversationId === id
    ) {
      clearSelectedConversation();
    }

    return succeeded;
  }

  return (
    <>
      {sidebarOpen && (
        <div
          className="mobile-overlay"
          onClick={closeSidebar}
        />
      )}

      <aside
        className={`sidebar ${
          sidebarOpen ? "sidebar-open" : ""
        }`}
      >
        <div className="brand">
          <div className="brand-icon">
            <BrainCircuit size={25} />
          </div>

          <div className="brand-copy">
            <h1>PPA</h1>
            <span>Personal AI Workspace</span>
          </div>

          <button
            className="mobile-close"
            onClick={closeSidebar}
            aria-label="Close navigation"
          >
            <X size={19} />
          </button>
        </div>

        <nav className="navigation">
          {navigationSections.map((section) => {
            const items = navigation.filter(
              (item) => item.section === section,
            );

            return (
              <div className="nav-section" key={section}>
                <p className="nav-heading">{section}</p>

                {items.map((item) => {
                  const Icon = item.icon;

                  return (
                    <button
                      key={item.label}
                      className={`nav-item ${
                        activePage === item.label
                          ? "nav-item-active"
                          : ""
                      } ${
                        !item.available
                          ? "nav-item-disabled"
                          : ""
                      }`}
                      onClick={() => {
                        if (item.available) {
                          navigate(item.label);
                        }
                      }}
                      disabled={!item.available}
                    >
                      <Icon size={18} />
                      <span>{item.label}</span>

                      {!item.available && (
                        <span className="coming-dot" />
                      )}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </nav>

        <div className="sidebar-conversations">
          <ConversationList
            conversations={conversations}
            activeConversationId={
              selectedConversationId ?? undefined
            }
            isLoading={isLoadingConversations}
            error={historyError}
            onSelect={handleSelectConversation}
            onRename={renameConversationById}
            onDelete={handleDeleteConversation}
            totalConversations={totalConversations}
            isLoadingMore={isLoadingMore}
            onLoadMore={loadMoreConversations}
          />
        </div>

        <div className="sidebar-bottom">

          <button
            className={`nav-item ${
              activePage === "Settings"
                ? "nav-item-active"
                : ""
            }`}
            onClick={() => navigate("Settings")}
          >
            <Settings size={18} />
            <span>Settings</span>
          </button>

          <div className="sidebar-footer">
            <div className="user-avatar">JH</div>

            <div className="user-copy">
              <strong>My Account</strong>
              <span>PPA workspace</span>
            </div>

            <ChevronDown size={16} />
          </div>
        </div>
      </aside>
    </>
  );
}
