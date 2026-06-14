import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        "status-healthy": "#22c55e",
        "status-degraded": "#f59e0b",
        "status-down": "#ef4444",
        "status-healed": "#6366f1",
      },
    },
  },
  plugins: [],
};

export default config;
