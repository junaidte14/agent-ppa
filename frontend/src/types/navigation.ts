
export type Page =
  | "Dashboard"
  | "Chat"
  | "Notes"
  | "Activity"
  | "Settings";

export type Navigate = (page: Page) => void;
