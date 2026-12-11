import { auth } from "@clerk/nextjs/server";
import { issueSignedToken } from "@vercel/blob";
import { type HandleUploadPresignedBody, handleUploadPresigned } from "@vercel/blob/client";
import { blobReadWriteToken, blobStoreId, blobWebhookPublicKey } from "@/lib/env";
import { problem } from "@/lib/problem";
import {
  isTokenRequest,
  NO_CALLBACKS_KEY,
  selfieSignedToken,
  uploadErrorStatus,
} from "@/lib/selfie-upload";

export const dynamic = "force-dynamic";

const getSignedToken = selfieSignedToken({
  userId: async () => (await auth()).userId,
  issue: issueSignedToken,
  storeId: blobStoreId(),
  readWriteToken: blobReadWriteToken(),
});

export async function POST(request: Request): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return problem(400, "Bad Request");
  }
  // only token requests: no upload-completed callbacks are asked for or accepted
  if (!isTokenRequest(body)) return problem(400, "Bad Request");
  try {
    const result = await handleUploadPresigned({
      body: body as HandleUploadPresignedBody,
      request,
      webhookPublicKey: blobWebhookPublicKey() ?? NO_CALLBACKS_KEY,
      getSignedToken,
    });
    return Response.json(result, { headers: { "cache-control": "no-store" } });
  } catch (error) {
    const status = uploadErrorStatus(error);
    return problem(status, status === 401 ? "Unauthorized" : "The selfie cannot be uploaded");
  }
}
