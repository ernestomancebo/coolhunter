import { describe, expect, it, vi } from "vitest";
import { isSelfiePathname } from "@/lib/selfie";
import { SelfieAttachmentAdapter, SelfieRejected, type Uploader } from "@/lib/selfie-attachments";

const USER = "user_2abcDEF";
const IDS = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"];

function adapter(userId: string | null = USER) {
  const ids = [...IDS];
  const upload = vi.fn<Uploader>(async (pathname, _body, options) => ({
    pathname,
    url: `https://store.private.blob.vercel-storage.com/${pathname}`,
    downloadUrl: "",
    contentType: options.contentType,
    contentDisposition: "",
    etag: "e",
  }));
  return {
    upload,
    adapter: new SelfieAttachmentAdapter(
      () => userId,
      upload,
      () => ids.shift()!,
    ),
  };
}

const photo = (type = "image/jpeg", size = 1024) =>
  new File([new Uint8Array(size)], "me.jpg", { type });

describe("SelfieAttachmentAdapter", () => {
  it("accepts the selfie image types", () => {
    expect(adapter().adapter.accept).toBe("image/jpeg,image/png,image/webp,image/heic,image/heif");
  });

  it("holds an image until send, uploading nothing", async () => {
    const { adapter: a, upload } = adapter();
    const pending = await a.add({ file: photo() });
    expect(pending).toMatchObject({
      id: IDS[0],
      type: "image",
      name: "me.jpg",
      contentType: "image/jpeg",
      status: { type: "requires-action", reason: "composer-send" },
    });
    expect(upload).not.toHaveBeenCalled();
  });

  it("refuses other types and photos over 10 MB", async () => {
    const { adapter: a } = adapter();
    await expect(a.add({ file: photo("image/gif") })).rejects.toBeInstanceOf(SelfieRejected);
    await expect(a.add({ file: photo("image/png", 10 * 1024 * 1024 + 1) })).rejects.toBeInstanceOf(
      SelfieRejected,
    );
  });

  it("uploads privately under the user's selfie prefix and sends only the pathname", async () => {
    const { adapter: a, upload } = adapter();
    const pending = await a.add({ file: photo("image/png") });
    const complete = await a.send(pending);

    const [pathname, body, options] = upload.mock.calls[0]!;
    expect(pathname).toBe(`selfies/${USER}/${IDS[1]}`);
    expect(isSelfiePathname(pathname, USER)).toBe(true);
    expect(body).toBe(pending.file);
    expect(options).toEqual({
      access: "private",
      handleUploadUrl: "/api/selfie",
      contentType: "image/png",
    });

    expect(complete).toEqual({
      id: IDS[0],
      type: "image",
      name: "me.jpg",
      contentType: "image/png",
      status: { type: "complete" },
      content: [
        {
          type: "file",
          data: pathname,
          sourceType: "id",
          mimeType: "image/png",
          filename: "me.jpg",
          providerMetadata: { coolhunter: { pathname } },
        },
      ],
    });
  });

  it("refuses to send without a signed-in user", async () => {
    const { adapter: a, upload } = adapter(null);
    const pending = await a.add({ file: photo() });
    await expect(a.send(pending)).rejects.toBeInstanceOf(SelfieRejected);
    expect(upload).not.toHaveBeenCalled();
  });
});
