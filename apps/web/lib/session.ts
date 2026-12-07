import { auth } from "@clerk/nextjs/server";
import type { Session } from "./backend";

/** The Clerk session of the request being handled (the proxy has run first). */
export async function clerkSession(): Promise<Session> {
  const { userId, getToken } = await auth();
  return { userId, getToken: () => getToken() };
}
