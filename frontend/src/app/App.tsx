import { useState } from "react";
import Sidebar from "../components/layout/Sidebar";
import ChatPage from "../features/chat/ChatPage";
import ActivityPage from "../features/activity/ActivityPage";
import NotesPage from "../features/notes/NotesPage";
import WorkspacePlaceholder from "../components/common/WorkspacePlaceholder";
import { ConversationProvider } from "../contexts/ConversationContext";

import type { Page } from "../types/navigation";

import "../styles/layout.css";
import "../styles/chat.css";

export default function App() {
  const [activePage, setActivePage] =
    useState<Page>("Chat");

  const [sidebarOpen, setSidebarOpen] =
    useState(false);

  function navigate(page: Page) {
    setActivePage(page);
    setSidebarOpen(false);
  }

  function renderPage() {
    switch (activePage) {

      case "Chat":
        return <ChatPage />;

      case "Notes":
        return <NotesPage />;

      case "Activity":
        return <ActivityPage />;

      default:
        return (
          <WorkspacePlaceholder
            page={activePage}
            navigate={navigate}
          />
        );
    }
  }

  return (
    <ConversationProvider>
      <div className="app-shell">
        <Sidebar
          activePage={activePage}
          navigate={navigate}
          sidebarOpen={sidebarOpen}
          closeSidebar={() => setSidebarOpen(false)}
        />

        <main className="main-area">
          <div className="page-content">
            {renderPage()}
          </div>
        </main>
      </div>
    </ConversationProvider>
  );
}
