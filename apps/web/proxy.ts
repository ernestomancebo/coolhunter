// Next.js 16 names the middleware file proxy.ts (middleware.ts before 16).
import { clerkMiddleware } from "@clerk/nextjs/server";
import { clerkPublishableKey, clerkSecretKey } from "@/lib/env";
import { unauthorized } from "@/lib/problem";
import { isApiPath, isPublicPath } from "@/lib/routes";

export default clerkMiddleware(
  async (auth, request) => {
    const { pathname } = request.nextUrl;
    if (isPublicPath(pathname)) return;
    if (isApiPath(pathname)) {
      // route handlers check the session again; this just answers early
      if (!(await auth()).userId) return unauthorized();
      return;
    }
    await auth.protect();
  },
  () => ({
    // our env names are prefixed, so the keys are passed explicitly
    secretKey: clerkSecretKey(),
    publishableKey: clerkPublishableKey,
    signInUrl: "/sign-in",
    signUpUrl: "/sign-up",
  }),
);

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    // Always run for API routes
    "/(api|trpc)(.*)",
    // Always run for Clerk-specific frontend API routes
    "/__clerk/(.*)",
  ],
};
