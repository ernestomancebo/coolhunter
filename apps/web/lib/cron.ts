/**
 * Vercel Cron calls GET with `Authorization: Bearer $CRON_SECRET`. The purge
 * itself (conversations idle past retention, selfies older than a day) runs in
 * the shopper API, which checks the same bearer.
 */
import { timingSafeEqual } from "node:crypto";
import { CORRELATION_HEADER, OIDC_HEADER, correlationId } from "./backend";
import { problem, unauthorized } from "./problem";

export type PurgeOptions = {
  secret: string | undefined;
  apiUrl: string;
  fetchImpl?: typeof fetch;
};

export function isCronRequest(request: Request, secret: string | undefined): boolean {
  if (!secret) return false;
  const given = Buffer.from(request.headers.get("authorization") ?? "");
  const expected = Buffer.from(`Bearer ${secret}`);
  return given.length === expected.length && timingSafeEqual(given, expected);
}

export async function purge(request: Request, options: PurgeOptions): Promise<Response> {
  if (!options.secret) return problem(404, "Not Found");
  if (!isCronRequest(request, options.secret)) return unauthorized();
  const headers = new Headers({
    authorization: `Bearer ${options.secret}`,
    accept: "application/json",
    [CORRELATION_HEADER]: correlationId(request),
  });
  const oidc = request.headers.get(OIDC_HEADER);
  if (oidc) headers.set(OIDC_HEADER, oidc);
  let upstream: Response;
  try {
    upstream = await (options.fetchImpl ?? fetch)(`${options.apiUrl}/internal/purge`, {
      method: "POST",
      headers,
      cache: "no-store",
    });
  } catch {
    return problem(502, "The shopper is unreachable");
  }
  const body = await upstream.text();
  return new Response(body, {
    status: upstream.status,
    headers: {
      "content-type": upstream.headers.get("content-type") ?? "application/json",
      "cache-control": "no-store",
    },
  });
}
