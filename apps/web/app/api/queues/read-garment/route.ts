/**
 * The closet's queue consumer. This route is public to Clerk and the queue SDK
 * authenticates nothing. Two things keep the public out: the queue trigger on it
 * in vercel.json, which makes Vercel Queues its only caller, and the signature on
 * each message, without which nothing reaches the API.
 */
import { handleCallback } from "@vercel/queue";
import { OIDC_HEADER } from "@/lib/backend";
import { readMessage, retryReading } from "@/lib/closet-queue";
import { apiUrl, closetReadSecret } from "@/lib/env";
import { problem } from "@/lib/problem";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

export async function POST(request: Request): Promise<Response> {
  // off Vercel there is no trigger on the route, and nothing sends to it
  if (!process.env.VERCEL) return problem(404, "Not Found");
  const oidc = request.headers.get(OIDC_HEADER);
  const deliver = handleCallback(
    (message) => readMessage(message, { secret: closetReadSecret(), apiUrl: apiUrl(), oidc }),
    { retry: (_error, { deliveryCount }) => ({ afterSeconds: retryReading(deliveryCount) }) },
  );
  return deliver(request);
}
