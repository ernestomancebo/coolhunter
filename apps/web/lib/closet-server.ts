import { closetPath } from "./api-route";
import { forward, type Session } from "./backend";
import { type ClosetStatus, type ClosetView, parseCloset, parseClosetStatus } from "./closet";
import { apiUrl as defaultApiUrl } from "./env";
import { PROFILE_TIMEOUT_MS } from "./profile-server";
import { clerkSession } from "./session";

type Options = { session: Session; apiUrl: string; fetchImpl?: typeof fetch; timeoutMs?: number };

/** The closet for a server page: "off" when the person does not have the feature, null on failure. */
export async function fetchCloset({
  session,
  apiUrl,
  fetchImpl,
  timeoutMs = PROFILE_TIMEOUT_MS,
}: Options): Promise<ClosetView | "off" | null> {
  try {
    const response = await forward(
      new Request("http://internal.invalid/", {
        method: "GET",
        signal: AbortSignal.timeout(timeoutMs),
      }),
      { session, apiUrl, path: closetPath(), fetchImpl },
    );
    if (response.status === 404) return "off";
    return response.ok ? parseCloset(await response.json()) : null;
  } catch {
    return null;
  }
}

/** The closet of the request being handled. */
export async function currentCloset(): Promise<ClosetView | "off" | null> {
  return fetchCloset({ session: await clerkSession(), apiUrl: defaultApiUrl() });
}

/** Shorter than a page's other reads: the mark is not worth holding a page for. */
export const STATUS_TIMEOUT_MS = 1000;
const OFF: ClosetStatus = { enabled: false, to_check: 0 };

/** The closet's mark in the navigation; off on any failure, so no page depends on it. */
export async function fetchClosetStatus({
  session,
  apiUrl,
  fetchImpl,
  timeoutMs = STATUS_TIMEOUT_MS,
}: Options): Promise<ClosetStatus> {
  try {
    const response = await forward(
      new Request("http://internal.invalid/", {
        method: "GET",
        signal: AbortSignal.timeout(timeoutMs),
      }),
      { session, apiUrl, path: closetPath("/status"), fetchImpl },
    );
    return (response.ok ? parseClosetStatus(await response.json()) : null) ?? OFF;
  } catch {
    return OFF;
  }
}

export async function currentClosetStatus(): Promise<ClosetStatus> {
  try {
    return await fetchClosetStatus({ session: await clerkSession(), apiUrl: defaultApiUrl() });
  } catch {
    return OFF;
  }
}

/** Where the wizard goes back to; only the two known values of `?from` choose, never a path. */
export function returnPath(from: string | string[] | undefined): "/closet" | "/closet/cleanup" {
  return from === "cleanup" ? "/closet/cleanup" : "/closet";
}
