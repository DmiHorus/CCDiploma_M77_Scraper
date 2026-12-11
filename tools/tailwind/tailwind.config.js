/** Build config for static/css/tailwind.css — see tools/tailwind/build.sh. */
module.exports = {
  content: [
    "../../src/ai_web_scraper/web/templates/**/*.html",
    "../../src/ai_web_scraper/web/static/js/**/*.js",
    "../../src/ai_web_scraper/web/routes/**/*.py",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      keyframes: {
        shimmer: { "0%": { backgroundPosition: "-400px 0" }, "100%": { backgroundPosition: "400px 0" } },
        fadein: { "0%": { opacity: 0, transform: "translateY(4px)" }, "100%": { opacity: 1, transform: "translateY(0)" } },
        pulseGlow: { "0%,100%": { opacity: 0.55 }, "50%": { opacity: 1 } },
      },
      animation: {
        shimmer: "shimmer 1.6s ease-in-out infinite",
        fadein: "fadein .3s ease-out both",
        pulseglow: "pulseGlow 2.2s ease-in-out infinite",
      },
    },
  },
};
