import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { FlatCompat } from "@eslint/eslintrc";

// eslint-config-next 15 ships a legacy (eslintrc) config; FlatCompat adapts it to ESLint 9 flat config.
const compat = new FlatCompat({ baseDirectory: dirname(fileURLToPath(import.meta.url)) });

export default [
  { ignores: [".next/**", "node_modules/**", "playwright-report/**", "test-results/**", "public/sw.js"] },
  ...compat.extends("next/core-web-vitals", "next/typescript"),
  // API payloads are untyped JSON rendered by generic screens; keep visible as warnings rather than block the build.
  { rules: { "@typescript-eslint/no-explicit-any": "warn" } },
];
