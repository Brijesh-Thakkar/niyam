import { cloudflareTest } from "@cloudflare/vitest-plugin";
import { defineProject } from "vitest/config";

export default defineProject({
  // The tests run inside the Workers runtime, so Web Crypto and fetch are the real ones.
  plugins: [cloudflareTest({ miniflare: { compatibilityDate: "2026-12-08" } })],
  test: { name: "edge" },
});
