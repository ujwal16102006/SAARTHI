import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-inter)", "system-ui", "sans-serif"],
        mono: ["var(--font-jetbrains-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        saarthi: {
          page: "#0D0D0F",
          panel: "#141418",
          stat: "#17171B",
          card: "#1B1B20",
          urgentCard: "#221416",
          bubbleCaller: "#1F1F25",
          bubbleAgent: "#2A1A1C",
          bubbleAgentBorder: "#4A2326",
          alertBg: "#2B0F11",
          border: "#24242A",
          cardBorder: "#26262C",
          red: "#ED2024",
          redHover: "#D81B1F",
          alertTitle: "#FF6B6E",
          alertBody: "#E6DADA",
          greenText: "#5FE0A3",
          greenBg: "#173D2C",
          amberText: "#F3C35B",
          amberBg: "#3D3015",
          chipNeutralBg: "#2A2A31",
          chipNeutralText: "#CFCFD4",
          textPrimary: "#E8E8EA",
          textMuted: "#8A8A92",
        },
      },
    },
  },
  plugins: [],
};

export default config;
