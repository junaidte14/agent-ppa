
import type { LucideIcon } from "lucide-react";

import {
  Activity,
  LayoutDashboard,
  MessageSquare,
  NotebookPen,
} from "lucide-react";

import type { Page } from "../types/navigation";

export interface NavigationItem {
  label: Page;
  icon: LucideIcon;
  section: string;
  available: boolean;
}

export const navigation: NavigationItem[] = [
  {
    label: "Dashboard",
    icon: LayoutDashboard,
    section: "WORKSPACE",
    available: true,
  },
  {
    label: "Chat",
    icon: MessageSquare,
    section: "WORKSPACE",
    available: true,
  },
  {
    label: "Notes",
    icon: NotebookPen,
    section: "WORKSPACE",
    available: true,
  },
  {
    label: "Activity",
    icon: Activity,
    section: "WORKSPACE",
    available: true,
  }
];

export const navigationSections = [
  "WORKSPACE"
];
