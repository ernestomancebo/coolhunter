/**
 * Images the user attaches go straight from the browser to the private Blob
 * store, at selfies/{clerkUserId}/{uuid}, when the message is sent. The message
 * then carries only that pathname, never image bytes: the file part's url is
 * the pathname and providerMetadata.coolhunter.pathname names it again, which
 * is what the shopper API reads.
 */
import type {
  AttachmentAdapter,
  CompleteAttachment,
  FileMessagePart,
  PendingAttachment,
} from "@assistant-ui/react";
import type { PutBlobResult } from "@vercel/blob";
import {
  isSelfieContentType,
  MAX_SELFIE_BYTES,
  SELFIE_CONTENT_TYPES,
  selfiePathname,
} from "./selfie";

export const SELFIE_UPLOAD_ROUTE = "/api/selfie";
export const PATHNAME_PROVIDER = "coolhunter";

export type Uploader = (
  pathname: string,
  body: File,
  options: { access: "private"; handleUploadUrl: string; contentType: string },
) => Promise<PutBlobResult>;

export class SelfieRejected extends Error {}

/**
 * Uploads one selfie to selfies/{userId}/{uuid} through the presigned token route and returns the
 * stored blob. The chat adapter and the colour study screens both use it.
 */
export async function uploadSelfie(
  file: File,
  userId: string,
  upload: Uploader,
  newId: () => string = () => crypto.randomUUID(),
  contentType: string = file.type,
): Promise<PutBlobResult> {
  return upload(selfiePathname(userId, newId()), file, {
    access: "private",
    handleUploadUrl: SELFIE_UPLOAD_ROUTE,
    contentType,
  });
}

/** The file part the API expects for one uploaded selfie. */
export function selfieFilePart(
  pathname: string,
  mediaType: string,
  filename: string,
): FileMessagePart {
  return {
    type: "file",
    data: pathname,
    // "id": sent as the url as it is, not wrapped in a data: URL
    sourceType: "id",
    mimeType: mediaType,
    filename,
    providerMetadata: { [PATHNAME_PROVIDER]: { pathname } },
  };
}

export class SelfieAttachmentAdapter implements AttachmentAdapter {
  accept = SELFIE_CONTENT_TYPES.join(",");

  constructor(
    private readonly userId: () => string | null | undefined,
    private readonly upload: Uploader,
    private readonly newId: () => string = () => crypto.randomUUID(),
  ) {}

  async add({ file }: { file: File }): Promise<PendingAttachment> {
    if (!isSelfieContentType(file.type)) {
      throw new SelfieRejected("Send a JPEG, PNG, WebP or HEIC photo.");
    }
    if (file.size > MAX_SELFIE_BYTES) {
      throw new SelfieRejected("That photo is over 10 MB.");
    }
    return {
      id: this.newId(),
      type: "image",
      name: file.name,
      contentType: file.type,
      file,
      status: { type: "requires-action", reason: "composer-send" },
    };
  }

  async send(attachment: PendingAttachment): Promise<CompleteAttachment> {
    const userId = this.userId();
    if (!userId) throw new SelfieRejected("Sign in to send a photo.");
    const contentType = attachment.contentType ?? attachment.file.type;
    const blob = await uploadSelfie(attachment.file, userId, this.upload, this.newId, contentType);
    return {
      id: attachment.id,
      type: "image",
      name: attachment.name,
      contentType,
      status: { type: "complete" },
      content: [selfieFilePart(blob.pathname, contentType, attachment.name)],
    };
  }

  async remove(): Promise<void> {
    // nothing is uploaded before send
  }
}
