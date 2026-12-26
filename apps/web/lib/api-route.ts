import { forward } from "./backend";
import { isGarmentId } from "./closet";
import { apiUrl } from "./env";
import { isSearchId } from "./products";
import { clerkSession } from "./session";

/** A route handler body: forward this request to `path` on the shopper API. */
export async function toShopper(request: Request, path: string): Promise<Response> {
  return forward(request, { session: await clerkSession(), apiUrl: apiUrl(), path });
}

/** A conversation id as the API accepts it; anything else is not found without a call. */
export function conversationPath(id: string, suffix = ""): string | null {
  return /^[A-Za-z0-9_-]{1,200}$/.test(id) ? `/v1/conversations/${id}${suffix}` : null;
}

/** A recorded search's pages, each segment encoded; null for an unusable id (not found, no call). */
export function searchPagesPath(id: string, searchId: string): string | null {
  if (!conversationPath(id) || !isSearchId(searchId)) return null;
  return `/v1/conversations/${encodeURIComponent(id)}/searches/${encodeURIComponent(searchId)}/pages`;
}

/** A path under the profile API, e.g. `profilePath("/colour-study")`. */
export function profilePath(suffix = ""): string {
  return `/v1/profile${suffix}`;
}

/** A path under the closet API, e.g. `closetPath("/answers")`. */
export function closetPath(suffix = ""): string {
  return `/v1/closet${suffix}`;
}

/** A garment's path; null for an id that is not a uuid (not found, no call). */
export function garmentPath(id: string, suffix = ""): string | null {
  return isGarmentId(id) ? closetPath(`/garments/${id}${suffix}`) : null;
}

/** A role's path; null for anything that is not a plain role name. */
export function rolePath(role: string): string | null {
  return /^[a-z_]{1,40}$/.test(role) ? closetPath(`/roles/${role}`) : null;
}
