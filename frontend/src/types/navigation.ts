export type Page = "Chat" | "Notes" | "Activity" | "Approvals" | "Settings";
export type Navigate = (page: Page) => void;
