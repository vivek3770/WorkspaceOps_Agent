import type { NextConfig } from "next";

const apiTarget = process.env.API_PROXY_TARGET ?? "https://workspaceops-agent.onrender.com";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${apiTarget}/:path*`,
      },
    ];
  },
};

export default nextConfig;
