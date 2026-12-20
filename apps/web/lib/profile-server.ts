import { parseFragranceDefinition, type FragranceDefinition } from "./fragrance-quiz";
import { forward, type Session } from "./backend";
import { apiUrl as defaultApiUrl } from "./env";
import { parseProfile, type ProfileView } from "./profile";
import { parseQuizDefinition, type QuizDefinition } from "./style-quiz";
import { profilePath } from "./api-route";
import { clerkSession } from "./session";

type Options = { session: Session; apiUrl: string; fetchImpl?: typeof fetch; timeoutMs?: number };

/** A server page waits this long for the API before it fails open. */
export const PROFILE_TIMEOUT_MS = 3000;

/** The signed-in user's profile for a server page; null on any failure, so the page can fail open. */
export async function fetchProfile({
  session,
  apiUrl,
  fetchImpl,
  timeoutMs = PROFILE_TIMEOUT_MS,
}: Options): Promise<ProfileView | null> {
  try {
    const response = await forward(
      new Request("http://internal.invalid/", {
        method: "GET",
        signal: AbortSignal.timeout(timeoutMs),
      }),
      {
        session,
        apiUrl,
        path: profilePath(),
        fetchImpl,
      },
    );
    return response.ok ? parseProfile(await response.json()) : null;
  } catch {
    return null;
  }
}

/** The profile of the request being handled, with the Clerk session and the configured API. */
export async function currentProfile(): Promise<ProfileView | null> {
  return fetchProfile({ session: await clerkSession(), apiUrl: defaultApiUrl() });
}

/** The style quiz's questions for a server page; null on any failure, so the page can show an error. */
export async function fetchQuizDefinition({
  session,
  apiUrl,
  fetchImpl,
  timeoutMs = PROFILE_TIMEOUT_MS,
}: Options): Promise<QuizDefinition | null> {
  try {
    const response = await forward(
      new Request("http://internal.invalid/", {
        method: "GET",
        signal: AbortSignal.timeout(timeoutMs),
      }),
      { session, apiUrl, path: profilePath("/style-quiz"), fetchImpl },
    );
    return response.ok ? parseQuizDefinition(await response.json()) : null;
  } catch {
    return null;
  }
}

/** The style quiz of the request being handled, with the Clerk session and the configured API. */
export async function currentQuizDefinition(): Promise<QuizDefinition | null> {
  return fetchQuizDefinition({ session: await clerkSession(), apiUrl: defaultApiUrl() });
}

export async function fetchFragranceDefinition({
  session,
  apiUrl,
  fetchImpl,
  timeoutMs = PROFILE_TIMEOUT_MS,
}: Options): Promise<FragranceDefinition | null> {
  try {
    const response = await forward(
      new Request("http://internal.invalid/", {
        method: "GET",
        signal: AbortSignal.timeout(timeoutMs),
      }),
      { session, apiUrl, path: profilePath("/fragrance-quiz"), fetchImpl },
    );
    return response.ok ? parseFragranceDefinition(await response.json()) : null;
  } catch {
    return null;
  }
}

export async function getFragranceQuizDefinition(): Promise<FragranceDefinition | null> {
  return fetchFragranceDefinition({ session: await clerkSession(), apiUrl: defaultApiUrl() });
}
