/**
 * Paths anyone may open: the landing page and privacy notice, the catalog agent
 * profile under /.well-known, signing in, the waitlist, and the cron (it has its
 * own secret).
 */
const PUBLIC = [
  /^\/$/,
  /^\/privacy$/,
  /^\/\.well-known\/.+$/,
  /^\/sign-in(\/.*)?$/,
  /^\/sign-up(\/.*)?$/,
  /^\/waitlist(\/.*)?$/,
  /^\/api\/cron\/.+$/,
];

export function isPublicPath(pathname: string): boolean {
  return PUBLIC.some((pattern) => pattern.test(pathname));
}

export function isApiPath(pathname: string): boolean {
  return pathname === "/api" || pathname.startsWith("/api/");
}
