
export type Page =
  | "Chat"
  | "Notes"
  | "Activity"
  | "Settings";

export type Navigate = (page: Page) => void;
