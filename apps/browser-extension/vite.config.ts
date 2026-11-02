import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { backendConfig } from "./scripts/backend-config.mjs";
export default defineConfig(({ mode }) => ({
  define: {
    __VTEX_PUBLIC_BACKEND_URL__: JSON.stringify(backendConfig(mode).remote),
  },
  plugins: [react()],
  build: {
    rollupOptions: {
      input: {
        panel: "panel.html",
        background: "src/background.ts",
        content: "src/content.ts",
      },
      output: {
        entryFileNames: (chunk) =>
          chunk.name === "panel" ? "assets/[name].js" : "[name].js",
      },
    },
  },
}));
