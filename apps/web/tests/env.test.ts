import { describe, expect, it } from "vitest";
import { blobReadWriteToken, blobWebhookPublicKey } from "@/lib/env";

const env = (values: Record<string, string>) => values as unknown as NodeJS.ProcessEnv;

describe("env", () => {
  it("reads the Blob webhook public key", () => {
    expect(blobWebhookPublicKey(env({ BLOB_WEBHOOK_PUBLIC_KEY: "pk" }))).toBe("pk");
  });

  it("treats an empty Blob webhook public key as unset", () => {
    expect(blobWebhookPublicKey(env({ BLOB_WEBHOOK_PUBLIC_KEY: "" }))).toBeUndefined();
    expect(blobWebhookPublicKey(env({}))).toBeUndefined();
  });

  it("reads the prefixed Blob read-write token only", () => {
    expect(blobReadWriteToken(env({ COOLHUNTER_BLOB_READ_WRITE_TOKEN: "rw" }))).toBe("rw");
    expect(blobReadWriteToken(env({ BLOB_READ_WRITE_TOKEN: "rw" }))).toBeUndefined();
    expect(blobReadWriteToken(env({ COOLHUNTER_BLOB_READ_WRITE_TOKEN: "" }))).toBeUndefined();
  });
});
