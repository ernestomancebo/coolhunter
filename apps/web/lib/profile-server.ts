import { forward, type Session } from "./backend";
import { apiUrl as defaultApiUrl } from "./env";
import { parseProfile, type ProfileView } from "./profile";
import { profilePath } from "./api-route";
import { clerkSession } from "./session";

type Options = { session: Session; apiUrl: string; fetchImpl?: typeof fetch };

/** The signed-in user's profile for a server page; null on any failure, so the page can fail open. */
export async function fetchProfile({ session, apiUrl, fetchImpl }: Options): Promise<ProfileView | null> {
  try {
    const response = await forward(new Request("http://internal.invalid/", { method: "GET" }), {
      session,
      apiUrl,
      path: profilePath(),
      fetchImpl,
    });
    return response.ok ? parseProfile(await response.json()) : null;
  } catch {
    return null;
  }
}

/** The profile of the request being handled, with the Clerk session and the configured API. */
export async function currentProfile(): Promise<ProfileView | null> {
  return fetchProfile({ session: await clerkSession(), apiUrl: defaultApiUrl() });
}
