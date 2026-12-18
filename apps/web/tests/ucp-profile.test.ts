import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const path = fileURLToPath(new URL("../public/.well-known/ucp/profile.json", import.meta.url));

const CAPABILITIES = [
  "dev.ucp.shopping.catalog.search",
  "dev.ucp.shopping.catalog.lookup",
  "dev.shopify.catalog.global",
];

describe("the UCP agent profile", () => {
  const profile = JSON.parse(readFileSync(path, "utf8"));

  it("declares the catalog capabilities at version 2026-08-25, and nothing else", () => {
    expect(profile.ucp.version).toBe("2026-08-25");
    expect(Object.keys(profile.ucp.capabilities).sort()).toEqual([...CAPABILITIES].sort());
    for (const name of CAPABILITIES) {
      const entries = profile.ucp.capabilities[name];
      expect(entries.length).toBeGreaterThan(0);
      for (const entry of entries) expect(entry.version).toBe("2026-08-25");
    }
  });

  it("speaks the shopping service over MCP", () => {
    const [service] = profile.ucp.services["dev.ucp.shopping"];
    expect(service.version).toBe("2026-08-25");
    expect(service.transport).toBe("mcp");
  });
});
