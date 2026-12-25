export type NavKey = "chat" | "profile";

export const NAV_ITEMS: readonly { key: NavKey; label: string; href: string }[] = [
  { key: "chat", label: "Chat", href: "/chat" },
  { key: "profile", label: "My Profile", href: "/profile" },
];
