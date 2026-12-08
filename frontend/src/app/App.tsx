import { useState } from "react";
import Sidebar from "../components/layout/Sidebar";
import Topbar from "../components/layout/Topbar";
import ChatPage from "../features/chat/ChatPage";
import ActivityPage from "../features/activity/ActivityPage";
import NotesPage from "../features/notes/NotesPage";
import SettingsPage from "../features/settings/SettingsPage";
import ApprovalsPage from "../features/approvals/ApprovalsPage";
import AuthPage from "../features/auth/AuthPage";
import { AuthProvider, useAuth } from "../contexts/AuthContext";
import { ConversationProvider } from "../contexts/ConversationContext";
import { useBackendHealth } from "../hooks/useBackendHealth";
import type { Page } from "../types/navigation";
import "../styles/layout.css";
import "../styles/chat.css";
import "../features/settings/settings.css";

function AuthenticatedApp(){
 const {isAuthenticated,isInitializing}=useAuth();
 const [activePage,setActivePage]=useState<Page>("Chat"); const [sidebarOpen,setSidebarOpen]=useState(false); const backendStatus=useBackendHealth();
 if(isInitializing)return <div className="app-loading"><div className="loading-mark">PPA</div><p>Securing your workspace…</p></div>;
 if(!isAuthenticated)return <AuthPage/>;
 function navigate(page:Page){setActivePage(page);setSidebarOpen(false);}
 function renderPage(){switch(activePage){case "Chat":return <ChatPage/>;case "Notes":return <NotesPage/>;case "Activity":return <ActivityPage/>;case "Approvals":return <ApprovalsPage/>;case "Settings":return <SettingsPage/>;}}
 return <ConversationProvider><div className="app-shell"><Sidebar activePage={activePage} navigate={navigate} sidebarOpen={sidebarOpen} closeSidebar={()=>setSidebarOpen(false)}/><main className="main-area"><Topbar activePage={activePage} backendStatus={backendStatus} navigate={navigate} openSidebar={()=>setSidebarOpen(true)}/><div className="page-content">{renderPage()}</div></main></div></ConversationProvider>;
}
export default function App(){return <AuthProvider><AuthenticatedApp/></AuthProvider>;}
