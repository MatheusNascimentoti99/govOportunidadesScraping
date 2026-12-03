export interface ApiProxyEnv {
  API_BASE_URL?: string;
  VERCEL?: string;
  VERCEL_ENV?: string;
  [key: string]: string | undefined;
}

export interface ApiRewriteRule {
  source: string;
  destination: string;
}

export const LOCAL_DEFAULT_API_BASE_URL = "http://localhost:8000";

const LOCALHOST_HOSTNAMES = new Set([
  "localhost",
  "127.0.0.1",
  "0.0.0.0",
  "::1",
  "[::1]",
]);

/**
 * Returns true when running inside a Vercel cloud deployment build (production or preview),
 * while leaving local builds and `vercel dev` (`VERCEL_ENV=development`) unrestricted.
 */
export function isVercelCloudDeployment(env: ApiProxyEnv): boolean {
  return (
    env.VERCEL_ENV === "production" ||
    env.VERCEL_ENV === "preview" ||
    (env.VERCEL === "1" && env.VERCEL_ENV !== "development")
  );
}

/**
 * Resolves and normalizes `API_BASE_URL` for Next.js `/api/:path*` rewrites.
 * Fails fast during Vercel cloud builds if `API_BASE_URL` is missing, invalid, or targets localhost.
 */
export function resolveApiBaseUrl(env: ApiProxyEnv = process.env): string {
  const raw = (env.API_BASE_URL ?? "").trim();
  const vercelCloud = isVercelCloudDeployment(env);

  if (!raw) {
    if (vercelCloud) {
      throw new Error(
        "API_BASE_URL is required on Vercel deployments (e.g. https://gov-oportunidades-scraping.vercel.app). Configure it in Vercel Project Settings > Environment Variables.",
      );
    }
    return LOCAL_DEFAULT_API_BASE_URL;
  }

  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(
      `Invalid API_BASE_URL "${raw}". Provide a full http:// or https:// base URL (e.g. https://gov-oportunidades-scraping.vercel.app).`,
    );
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error(
      `Invalid API_BASE_URL protocol "${parsed.protocol}". Only http:// and https:// URLs are supported.`,
    );
  }

  if (parsed.search || parsed.hash || parsed.username || parsed.password) {
    throw new Error(
      `Invalid API_BASE_URL "${raw}". Base URL must not include credentials, query strings, or hash fragments.`,
    );
  }

  const hostname = parsed.hostname.toLowerCase();
  if (vercelCloud && (LOCALHOST_HOSTNAMES.has(hostname) || hostname.endsWith(".localhost"))) {
    throw new Error(
      `Invalid API_BASE_URL "${raw}" for Vercel deployment: localhost targets are unreachable from Vercel.`,
    );
  }

  let pathname = parsed.pathname.replace(/\/+$/, "");
  if (pathname === "/api") {
    pathname = "";
  }

  return `${parsed.origin}${pathname}`;
}

/**
 * Builds the Next.js rewrite rule that proxies `/api/:path*` to the FastAPI backend.
 */
export function buildApiRewrites(env: ApiProxyEnv = process.env): ApiRewriteRule[] {
  const apiBaseUrl = resolveApiBaseUrl(env);
  return [
    {
      source: "/api/:path*",
      destination: `${apiBaseUrl}/api/:path*`,
    },
  ];
}
