import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  // no SDK telemetry: Clerk reads this name on the server and in the browser
  env: { NEXT_PUBLIC_CLERK_TELEMETRY_DISABLED: "1" },
  // `next dev` would otherwise write an AGENTS.md here on every start
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
