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

/** A search reference as the API accepts it: a generated id, or a legacy part's `<message id>.<n>`. */
const SEARCH_ID = /^[A-Za-z0-9_-]{1,200}(\.[0-9]{1,3})?$/;

/** A recorded search's pages, each segment encoded; null for an unusable id (not found, no call). */
export function searchPagesPath(id: string, searchId: string): string | null {
  if (!conversationPath(id) || !SEARCH_ID.test(searchId)) return null;
  return `/v1/conversations/${encodeURIComponent(id)}/searches/${encodeURIComponent(searchId)}/pages`;
}

/** A path under the profile API, e.g. `profilePath("/colour-study")`. */
export function profilePath(suffix = ""): string {
  return `/v1/profile${suffix}`;
}
