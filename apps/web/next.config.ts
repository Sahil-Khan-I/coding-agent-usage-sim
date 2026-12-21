import type { NextConfig } from "next";

const apiTarget = process.env.AGENTSCOPE_API_URL || "http://127.0.0.1:4318";

const nextConfig: NextConfig = {
  transpilePackages: [
    "@agentscope/schemas",
    "@agentscope/pricing",
    "@agentscope/analytics",
    "@agentscope/simulator",
  ],
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${apiTarget}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
