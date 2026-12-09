import { describe, expect, it } from "vitest";
import { blobWebhookPublicKey } from "@/lib/env";

const env = (values: Record<string, string>) => values as unknown as NodeJS.ProcessEnv;

describe("env", () => {
  it("reads the Blob webhook public key", () => {
    expect(blobWebhookPublicKey(env({ BLOB_WEBHOOK_PUBLIC_KEY: "pk" }))).toBe("pk");
  });

  it("treats an empty Blob webhook public key as unset", () => {
    expect(blobWebhookPublicKey(env({ BLOB_WEBHOOK_PUBLIC_KEY: "" }))).toBeUndefined();
    expect(blobWebhookPublicKey(env({}))).toBeUndefined();
  });
});
