import { resolve } from "node:path";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [tailwindcss()],
  base: "/static/store/dist/",
  resolve: {
    alias: [
      {
        find: /^sweetalert2$/,
        replacement: resolve(__dirname, "node_modules/sweetalert2/dist/sweetalert2.esm.js"),
      },
    ],
  },
  build: {
    outDir: resolve(__dirname, "static/store/dist"),
    emptyOutDir: true,
    cssCodeSplit: true,
    sourcemap: false,
    rollupOptions: {
      input: {
        storefront: resolve(__dirname, "frontend/src/storefront/main.ts"),
        "storefront-styles": resolve(__dirname, "frontend/src/styles/storefront.css"),
        admin: resolve(__dirname, "frontend/src/admin/main.ts"),
        admin_catalog: resolve(__dirname, "frontend/src/admin/catalog.ts"),
        "admin-styles": resolve(__dirname, "frontend/src/styles/admin.css"),
      },
      output: {
        entryFileNames: "[name].js",
        chunkFileNames: "chunks/[name]-[hash].js",
        assetFileNames: (assetInfo) => {
          if (assetInfo.name === "storefront-styles.css") return "storefront.css";
          if (assetInfo.name === "admin-styles.css") return "admin.css";
          return "assets/[name]-[hash][extname]";
        },
      },
    },
  },
});
