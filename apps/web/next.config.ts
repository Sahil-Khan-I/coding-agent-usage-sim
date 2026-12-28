import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  transpilePackages: [
    "@agentscope/schemas",
    "@agentscope/pricing",
    "@agentscope/analytics",
    "@agentscope/simulator",
  ],
};

export default nextConfig;
