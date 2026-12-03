import { describe, expect, it } from "vitest";
import {
  LOCAL_DEFAULT_API_BASE_URL,
  buildApiRewrites,
  isVercelCloudDeployment,
  resolveApiBaseUrl,
} from "../api-proxy-config";

describe("api-proxy-config", () => {
  describe("isVercelCloudDeployment", () => {
    it("returns false locally and under vercel dev", () => {
      expect(isVercelCloudDeployment({})).toBe(false);
      expect(isVercelCloudDeployment({ VERCEL: "1", VERCEL_ENV: "development" })).toBe(false);
    });

    it("returns true for Vercel production, preview, and VERCEL=1 without VERCEL_ENV", () => {
      expect(isVercelCloudDeployment({ VERCEL: "1", VERCEL_ENV: "production" })).toBe(true);
      expect(isVercelCloudDeployment({ VERCEL: "1", VERCEL_ENV: "preview" })).toBe(true);
      expect(isVercelCloudDeployment({ VERCEL: "1" })).toBe(true);
      expect(isVercelCloudDeployment({ VERCEL_ENV: "production" })).toBe(true);
    });
  });

  describe("resolveApiBaseUrl", () => {
    it("falls back to http://localhost:8000 locally and under vercel dev", () => {
      expect(resolveApiBaseUrl({})).toBe(LOCAL_DEFAULT_API_BASE_URL);
      expect(resolveApiBaseUrl({ API_BASE_URL: "   " })).toBe(LOCAL_DEFAULT_API_BASE_URL);
      expect(resolveApiBaseUrl({ VERCEL: "1", VERCEL_ENV: "development" })).toBe(
        LOCAL_DEFAULT_API_BASE_URL,
      );
    });

    it("trims whitespace, strips trailing slashes and redundant /api suffix, and preserves subpaths", () => {
      expect(
        resolveApiBaseUrl({
          API_BASE_URL: "  https://gov-oportunidades-scraping.vercel.app///  ",
          VERCEL: "1",
          VERCEL_ENV: "production",
        }),
      ).toBe("https://gov-oportunidades-scraping.vercel.app");

      expect(
        resolveApiBaseUrl({
          API_BASE_URL: "https://gov-oportunidades-scraping.vercel.app/api",
          VERCEL: "1",
          VERCEL_ENV: "preview",
        }),
      ).toBe("https://gov-oportunidades-scraping.vercel.app");

      expect(
        resolveApiBaseUrl({
          API_BASE_URL: "https://gov-oportunidades-scraping.vercel.app/api/",
          VERCEL: "1",
          VERCEL_ENV: "production",
        }),
      ).toBe("https://gov-oportunidades-scraping.vercel.app");

      expect(
        resolveApiBaseUrl({
          API_BASE_URL: "https://example.com/backend/",
          VERCEL: "1",
          VERCEL_ENV: "production",
        }),
      ).toBe("https://example.com/backend");
    });

    it("fails fast on Vercel cloud builds when API_BASE_URL is missing or blank", () => {
      expect(() => resolveApiBaseUrl({ VERCEL: "1", VERCEL_ENV: "production" })).toThrow(
        /API_BASE_URL/,
      );
      expect(() =>
        resolveApiBaseUrl({ VERCEL: "1", VERCEL_ENV: "preview", API_BASE_URL: "  " }),
      ).toThrow(/API_BASE_URL/);
      expect(() => resolveApiBaseUrl({ VERCEL: "1" })).toThrow(/API_BASE_URL/);
    });

    it("fails fast on Vercel cloud builds when API_BASE_URL targets localhost", () => {
      for (const localhostUrl of [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://0.0.0.0:8000",
        "http://[::1]:8000",
        "http://api.localhost:8000",
      ]) {
        expect(() =>
          resolveApiBaseUrl({
            API_BASE_URL: localhostUrl,
            VERCEL: "1",
            VERCEL_ENV: "production",
          }),
        ).toThrow(/localhost/i);
      }
    });

    it("fails fast when API_BASE_URL is malformed or contains disallowed components", () => {
      for (const badUrl of [
        "gov-oportunidades-scraping.vercel.app",
        "ftp://gov-oportunidades-scraping.vercel.app",
        "https://gov-oportunidades-scraping.vercel.app?foo=bar",
        "https://gov-oportunidades-scraping.vercel.app#section",
        "https://user:pass@gov-oportunidades-scraping.vercel.app",
      ]) {
        expect(() => resolveApiBaseUrl({ API_BASE_URL: badUrl })).toThrow(/API_BASE_URL/);
      }
    });
  });

  describe("buildApiRewrites", () => {
    it("returns the /api/:path* rewrite pointing at the resolved base URL", () => {
      expect(buildApiRewrites({})).toEqual([
        {
          source: "/api/:path*",
          destination: "http://localhost:8000/api/:path*",
        },
      ]);

      expect(
        buildApiRewrites({
          API_BASE_URL: "https://gov-oportunidades-scraping.vercel.app/api/",
          VERCEL: "1",
          VERCEL_ENV: "production",
        }),
      ).toEqual([
        {
          source: "/api/:path*",
          destination: "https://gov-oportunidades-scraping.vercel.app/api/:path*",
        },
      ]);
    });
  });
});
