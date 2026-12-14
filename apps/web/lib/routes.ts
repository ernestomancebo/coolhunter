/**
 * Paths anyone may open: signing in, the waitlist, the cron (it has its own secret)
 * and /.well-known/ (the UCP agent profile Shopify's catalog reads).
 */
const PUBLIC = [
  /^\/sign-in(\/.*)?$/,
  /^\/sign-up(\/.*)?$/,
  /^\/waitlist(\/.*)?$/,
  /^\/api\/cron\/.+$/,
  /^\/\.well-known\/.+$/,
];

export function isPublicPath(pathname: string): boolean {
  return PUBLIC.some((pattern) => pattern.test(pathname));
}

export function isApiPath(pathname: string): boolean {
  return pathname === "/api" || pathname.startsWith("/api/");
}
