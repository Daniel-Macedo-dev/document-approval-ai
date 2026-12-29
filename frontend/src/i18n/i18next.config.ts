import { defineConfig } from "i18next-cli"

// Read by scripts/check.sh with -c; the paths are relative to frontend/
export default defineConfig({
  locales: ["pt-BR", "en"],
  extract: {
    input: ["src/**/*.{ts,tsx}"],
    ignore: [
      "src/client/**",
      "src/components/ui/**",
      "src/routeTree.gen.ts",
      "src/i18n/i18next.config.ts",
    ],
    output: "src/i18n/locales/{{language}}/{{namespace}}.json",
    defaultNS: "common",
    // Keys built from a code or a name of the API
    preservePatterns: [
      "codes:reason.*",
      "codes:refusal.*",
      "fields:*",
      "document:key.*",
      "document:missing.*",
      "document:rule.*",
      "document:side.*",
      "document:value.*",
      "document:why.*",
    ],
  },
})
