import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// One JavaScript file and one CSS file, which scripts/inline.mjs then puts inside ../ui/index.html.
// The page must stay a single file: web_app.py serves only ui/index.html, and its security rules
// allow scripts and styles written inside the page but nothing loaded from elsewhere.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    modulePreload: false,
    cssCodeSplit: false,
    assetsInlineLimit: 100000000,
    rolldownOptions: { output: { codeSplitting: false } },
  },
});
