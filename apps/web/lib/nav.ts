export type NavKey = "chat" | "closet" | "profile";

type NavItem = { key: NavKey; label: string; href: string };

export const NAV_ITEMS: readonly NavItem[] = [
  { key: "chat", label: "Chat", href: "/chat" },
  { key: "profile", label: "My Profile", href: "/profile" },
];

const CLOSET: NavItem = { key: "closet", label: "Closet", href: "/closet" };

/** The navigation, with Closet after Chat for someone who has it. */
export function navItems(closet: boolean): readonly NavItem[] {
  return closet ? [NAV_ITEMS[0]!, CLOSET, ...NAV_ITEMS.slice(1)] : NAV_ITEMS;
}
