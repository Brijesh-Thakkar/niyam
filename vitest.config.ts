import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    projects: ["apps/edge", "apps/web"],
    coverage: {
      // Istanbul, because the Workers runtime has no V8 coverage.
      provider: "istanbul",
      include: ["apps/*/src/**/*.{ts,tsx}"],
      reporter: ["text"],
      reportsDirectory: ".cache/coverage-web",
      thresholds: {
        // PRD 16, "Test expectations". Request signing needs all of it.
        statements: 85,
        branches: 85,
        functions: 85,
        lines: 85,
        "apps/edge/src/signing.ts": { 100: true },
      },
    },
  },
});
