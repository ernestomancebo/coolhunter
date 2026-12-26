import { issueSignedToken } from "@vercel/blob";
import { type HandleUploadPresignedBody, handleUploadPresigned } from "@vercel/blob/client";
import { askMayUpload, closetSignedToken, closetUploadErrorStatus } from "@/lib/closet-upload";
import { apiUrl, blobReadWriteToken, blobStoreId, blobWebhookPublicKey } from "@/lib/env";
import { problem } from "@/lib/problem";
import { isTokenRequest, NO_CALLBACKS_KEY } from "@/lib/selfie-upload";
import { clerkSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return problem(400, "Bad Request");
  }
  // only token requests: no upload-completed callbacks are asked for or accepted
  if (!isTokenRequest(body)) return problem(400, "Bad Request");
  const session = await clerkSession();
  try {
    const result = await handleUploadPresigned({
      body: body as HandleUploadPresignedBody,
      request,
      webhookPublicKey: blobWebhookPublicKey() ?? NO_CALLBACKS_KEY,
      getSignedToken: closetSignedToken({
        userId: async () => session.userId,
        mayUpload: (pathname) => askMayUpload(request, pathname, { session, apiUrl: apiUrl() }),
        issue: issueSignedToken,
        storeId: blobStoreId(),
        readWriteToken: blobReadWriteToken(),
      }),
    });
    return Response.json(result, { headers: { "cache-control": "no-store" } });
  } catch (error) {
    const status = closetUploadErrorStatus(error);
    return problem(status, status === 401 ? "Unauthorized" : "The photo cannot be uploaded");
  }
}
