/** The cookie that remembers whether the sidebar is an icon rail, so the server renders it right the first time. */
export const SIDEBAR_COOKIE = "sidebar";

const COLLAPSED = "collapsed";

/** True only for the stored "collapsed" value; a missing or unknown cookie means open. */
export function isCollapsed(value: string | undefined): boolean {
  return value === COLLAPSED;
}

/** The `document.cookie` string that stores the state for a year, site-wide. */
export function sidebarCookie(collapsed: boolean): string {
  return `${SIDEBAR_COOKIE}=${collapsed ? COLLAPSED : "open"}; path=/; max-age=31536000; samesite=lax`;
}
