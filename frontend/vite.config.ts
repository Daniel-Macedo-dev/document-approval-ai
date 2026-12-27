import path from "node:path"
import tailwindcss from "@tailwindcss/vite"
import { tanstackRouter } from "@tanstack/router-plugin/vite"
import react from "@vitejs/plugin-react-swc"
import { defineConfig, loadEnv } from "vite"

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  // The API port on this machine, from the .env at the repository root
  const root = path.resolve(import.meta.dirname, "..")
  const { API_PORT = "8000" } = loadEnv(mode, root, "API_")

  return {
    build: {
      outDir: "../backend/app/frontend",
      emptyOutDir: true,
    },
    resolve: {
      alias: {
        "@": path.resolve(import.meta.dirname, "./src"),
      },
    },
    server: {
      // The dev server passes API calls on, as the built app is served by the API
      proxy: { "/api": `http://127.0.0.1:${API_PORT}` },
    },
    plugins: [
      tanstackRouter({
        target: "react",
        autoCodeSplitting: true,
      }),
      react(),
      tailwindcss(),
    ],
  }
})
