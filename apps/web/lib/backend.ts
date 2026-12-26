/**
 * Forwards a browser request to the shopper API as the signed-in Clerk user.
 *
 * The browser only talks to this app; the API sees `Authorization: Bearer
 * <Clerk session token>` and, on Vercel, the deployment's OIDC token, which it
 * uses for AI Gateway and Blob. Responses (the chat's SSE stream included) are
 * passed back unbuffered with the headers the AI SDK reads.
 *
 * Each forwarded request carries an X-Correlation-Id: the incoming one when it is
 * well formed, else a new one. The API puts it on its request span and its logs,
 * which ties this app's records to the API's.
 */
import { problem, unauthorized } from "./problem";

export type Session = {
  userId: string | null;
  getToken: () => Promise<string | null>;
};

export type ForwardOptions = {
  session: Session;
  apiUrl: string;
  /** The API path, starting with "/" (e.g. "/v1/chat"). */
  path: string;
  fetchImpl?: typeof fetch;
};

export const OIDC_HEADER = "x-vercel-oidc-token";
export const CORRELATION_HEADER = "x-correlation-id";

/** What the API accepts as a correlation id (entrypoints/correlation.py). */
const WELL_FORMED_ID = /^[A-Za-z0-9._-]{1,128}$/;

export function correlationId(request: Request): string {
  const incoming = request.headers.get(CORRELATION_HEADER);
  return incoming && WELL_FORMED_ID.test(incoming) ? incoming : crypto.randomUUID();
}

/** Response headers worth passing back; hop-by-hop and encoding headers are not. */
const PASSED_BACK = [
  "content-type",
  "cache-control",
  "x-vercel-ai-ui-message-stream",
  "x-accel-buffering",
  "www-authenticate",
  "location",
  "x-content-type-options",
  CORRELATION_HEADER,
] as const;

const NO_BODY_METHODS = new Set(["GET", "HEAD", "DELETE"]);

export async function forward(request: Request, options: ForwardOptions): Promise<Response> {
  const { session, apiUrl, path } = options;
  const fetchImpl = options.fetchImpl ?? fetch;
  if (!session.userId) return unauthorized();
  const token = await session.getToken();
  if (!token) return unauthorized();

  const headers = new Headers({
    authorization: `Bearer ${token}`,
    accept: request.headers.get("accept") ?? "application/json",
    [CORRELATION_HEADER]: correlationId(request),
  });
  const oidc = request.headers.get(OIDC_HEADER);
  if (oidc) headers.set(OIDC_HEADER, oidc);

  const method = request.method.toUpperCase();
  let body: string | undefined;
  if (!NO_BODY_METHODS.has(method)) {
    body = await request.text();
    headers.set("content-type", request.headers.get("content-type") ?? "application/json");
  }

  let upstream: Response;
  try {
    upstream = await fetchImpl(`${apiUrl}${path}`, {
      method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
      signal: request.signal,
    });
  } catch {
    return problem(502, "The shopper is unreachable");
  }

  const passed = new Headers();
  for (const name of PASSED_BACK) {
    const value = upstream.headers.get(name);
    if (value !== null) passed.set(name, value);
  }
  const empty = upstream.status === 204 || upstream.status === 304 || method === "HEAD";
  return new Response(empty ? null : upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: passed,
  });
}
