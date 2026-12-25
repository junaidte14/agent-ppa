import { BrainCircuit, LogOut, Settings, X } from "lucide-react";
import { navigation, navigationSections } from "../../app/navigation";
import type { Navigate, Page } from "../../types/navigation";
import ConversationList from "../../features/chat/ConversationList";
import { useConversationContext } from "../../contexts/ConversationContext";
import { useAuth } from "../../contexts/AuthContext";

interface SidebarProps { 
    activePage: Page; 
    navigate: Navigate; 
    sidebarOpen: boolean; 
    closeSidebar: () => void; 
}

export default function Sidebar({ activePage, navigate, sidebarOpen, closeSidebar }: SidebarProps) {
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
        deleteConversationById 
    } = useConversationContext();
    const { user, logout } = useAuth();
    function handleSelectConversation(id: string) { 
        selectConversation(id); 
        navigate("Chat"); 
    }
    async function handleDeleteConversation(id: string) { 
        const succeeded = await deleteConversationById(id); 
        if (succeeded && selectedConversationId === id) clearSelectedConversation(); 
        return succeeded; 
    }
    const displayName = String(user?.full_name || user?.email || "My Account"); 
    const initials = displayName.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map(part => part[0]?.toUpperCase()).join("") || "U";

    return <>
        {sidebarOpen && <div className="mobile-overlay" onClick={closeSidebar} />}
        <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`}>
            <div className="brand">
                <div className="brand-icon">
                    <BrainCircuit size={25} />
                </div>
                <div className="brand-copy">
                    <h1>PPA</h1>
                    <span>Personal AI Workspace</span>
                </div>
                <button className="mobile-close" onClick={closeSidebar} aria-label="Close navigation">
                    <X size={19} />
                </button>
            </div>
            <nav className="navigation">{navigationSections.map(section => <div className="nav-section" key={section}><p className="nav-heading">{section}</p>{navigation.filter(item => item.section === section).map(item => { const Icon = item.icon; return <button key={item.label} className={`nav-item ${activePage === item.label ? "nav-item-active" : ""}`} onClick={() => navigate(item.label)}><Icon size={18} /><span>{item.label}</span></button>; })}</div>)}</nav>
            <div className="sidebar-conversations">
                <ConversationList conversations={conversations} activeConversationId={selectedConversationId ?? undefined} isLoading={isLoadingConversations} error={historyError} onSelect={handleSelectConversation} onRename={renameConversationById} onDelete={handleDeleteConversation} totalConversations={totalConversations} isLoadingMore={isLoadingMore} onLoadMore={loadMoreConversations} />
            </div>
            <div className="sidebar-bottom">
                <button className={`nav-item ${activePage === "Settings" ? "nav-item-active" : ""}`} onClick={() => navigate("Settings")}>
                    <Settings size={18} /><span>Settings</span>
                </button>
                <div className="sidebar-footer">
                    <div className="user-avatar">{initials}</div>
                    <div className="user-copy">
                        <strong title={displayName}>{displayName}</strong>
                        <span>{String(user?.role ?? "Personal workspace")}</span>
                    </div>
                    <button className="sidebar-logout" title="Sign out" aria-label="Sign out" onClick={() => void logout()}>
                        <LogOut size={16} />
                    </button>
                </div>
            </div>
        </aside>
    </>;
}
