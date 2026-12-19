import { forward } from "./backend";
import { apiUrl } from "./env";
import { clerkSession } from "./session";

/** A route handler body: forward this request to `path` on the shopper API. */
export async function toShopper(request: Request, path: string): Promise<Response> {
  return forward(request, { session: await clerkSession(), apiUrl: apiUrl(), path });
}

/** A conversation id as the API accepts it; anything else is not found without a call. */
export function conversationPath(id: string, suffix = ""): string | null {
  return /^[A-Za-z0-9_-]{1,200}$/.test(id) ? `/v1/conversations/${id}${suffix}` : null;
}

/** A path under the profile API, e.g. `profilePath("/colour-study")`. */
export function profilePath(suffix = ""): string {
  return `/v1/profile${suffix}`;
}
