import { fileURLToPath } from "node:url";

import { cloudflareTest } from "@cloudflare/vitest-plugin";
import { defineProject } from "vitest/config";
import { unstable_readConfig } from "wrangler";

// Not the whole configuration, because that needs the built page. Only what changes the runtime.
const { compatibility_date, compatibility_flags } = unstable_readConfig({
  config: fileURLToPath(new URL("wrangler.jsonc", import.meta.url)),
});

export default defineProject({
  // The tests run inside the Workers runtime, so Web Crypto and fetch are the real ones.
  plugins: [
    cloudflareTest({
      miniflare: {
        compatibilityDate: compatibility_date ?? "",
        compatibilityFlags: compatibility_flags,
      },
    }),
  ],
  test: { name: "edge" },
});
