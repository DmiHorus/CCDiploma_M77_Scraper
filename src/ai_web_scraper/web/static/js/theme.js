import { $ } from "./util.js";

export function initTheme() {
  const themeToggle = $("#theme-toggle");
  if (themeToggle) {
    themeToggle.addEventListener("click", () => {
      const isLight = document.documentElement.classList.toggle("theme-light");
      try {
        localStorage.setItem("scraper-theme", isLight ? "light" : "dark");
      } catch (e) {}
    });
  }
}
