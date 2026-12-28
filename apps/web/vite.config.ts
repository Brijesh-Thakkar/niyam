import { headersFile } from "@niyam/edge/security-headers";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/** Writes the `_headers` file, which tells Cloudflare the headers for static files (SEC-17). */
function securityHeaders(): Plugin {
  return {
    name: "niyam:security-headers",
    apply: "build",
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "_headers", source: headersFile() });
    },
  };
}

export default defineConfig({
  root: import.meta.dirname,
  plugins: [react(), tailwindcss(), securityHeaders()],
  build: {
    emptyOutDir: true,
    // The Content Security Policy doesn't allow data: addresses.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    rolldownOptions: {
      input: ["index.html", "how-it-works.html"].map((name) => `${import.meta.dirname}/${name}`),
    },
  },
});
