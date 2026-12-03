import type { NextConfig } from "next";
import { buildApiRewrites } from "./src/lib/api-proxy-config";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async rewrites() {
    return buildApiRewrites(process.env);
  },
};

export default nextConfig;
