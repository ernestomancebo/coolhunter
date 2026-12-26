/**
 * The closet's queue consumer. This route is public to Clerk and the queue SDK
 * authenticates nothing: what keeps the public out is the queue trigger on it in
 * vercel.json, which makes Vercel Queues its only caller. Never remove one
 * without the other.
 */
import { handleCallback } from "@vercel/queue";
import { OIDC_HEADER } from "@/lib/backend";
import { readMessage, retryReading } from "@/lib/closet-queue";
import { apiUrl, closetReadSecret } from "@/lib/env";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

export async function POST(request: Request): Promise<Response> {
  // off Vercel there is no trigger to protect the route, and nothing sends to it
  if (!process.env.VERCEL) return problem(404, "Not Found");
  const oidc = request.headers.get(OIDC_HEADER);
  const deliver = handleCallback(
    (message) => readMessage(message, { secret: closetReadSecret(), apiUrl: apiUrl(), oidc }),
    { retry: (_error, { deliveryCount }) => ({ afterSeconds: retryReading(deliveryCount) }) },
  );
  return deliver(request);
}
