import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Two sites from one codebase:
//   engine (default): talks to the engine server, zero mock data.
//   demo (VITE_SITE=demo or --mode demo): the scripted Wizard-of-Oz experience.
// The data source is swapped by alias, so demo code is never bundled into the engine site.
export default defineConfig(({ mode }) => {
  const demo = mode === "demo" || process.env.VITE_SITE === "demo";
  const src = (p: string) => fileURLToPath(new URL(p, import.meta.url));
  return {
    plugins: [react(), tailwindcss()],
    define: { __SITE__: JSON.stringify(demo ? "demo" : "engine") },
    resolve: {
      alias: { "@source": src(demo ? "./src/demo/source.ts" : "./src/lib/engineSource.ts") },
    },
    server: {
      // `npm run dev` against a local engine server: /api is proxied, same origin.
      proxy: { "/api": "http://127.0.0.1:8000" },
    },
  };
});
