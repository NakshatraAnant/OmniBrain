import type { Config } from "tailwindcss";

const c = (v: string) => `rgb(var(--${v}) / <alpha-value>)`;

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        bg: c("bg"), "bg-2": c("bg-2"), panel: c("panel"), "panel-2": c("panel-2"), line: c("line"), "line-strong": c("line-strong"),
        ink: c("ink"), mute: c("mute"), accent: c("accent"), "accent-2": c("accent-2"), "accent-ink": c("accent-ink"),
        good: c("good"), warn: c("warn"), bad: c("bad"), info: c("info"),
      },
      fontFamily: {
        sans: ["Inter Variable", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ["JetBrains Mono Variable", "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      borderRadius: { xl: "14px", "2xl": "18px" },
      boxShadow: {
        soft: "0 1px 2px rgb(var(--shadow) / .04), 0 4px 16px -8px rgb(var(--shadow) / .08)",
        pop: "0 24px 60px -20px rgb(var(--shadow) / .35)",
        glow: "0 8px 24px -10px rgb(var(--accent) / .55)",
      },
    },
  },
  plugins: [],
} satisfies Config;
