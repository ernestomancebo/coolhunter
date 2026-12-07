/** Paths anyone may open: signing in, the waitlist, and the cron (it has its own secret). */
const PUBLIC = [/^\/sign-in(\/.*)?$/, /^\/sign-up(\/.*)?$/, /^\/waitlist(\/.*)?$/, /^\/api\/cron\/.+$/];

export function isPublicPath(pathname: string): boolean {
  return PUBLIC.some((pattern) => pattern.test(pathname));
}

export function isApiPath(pathname: string): boolean {
  return pathname === "/api" || pathname.startsWith("/api/");
}
