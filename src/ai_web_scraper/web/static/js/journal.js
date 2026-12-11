import { $, $$, copyToClipboard, pluralizeRu } from "./util.js";

export function initJournal() {
  const journalList = $("[data-journal-list]");
  if (journalList) {
    $("[data-journal-source]")?.addEventListener("change", (event) => {
      const source = event.target.value;
      let shown = 0;
      $$("[data-journal-entry]", journalList).forEach((entry) => {
        entry.hidden = Boolean(source) && entry.dataset.source !== source;
        if (!entry.hidden) shown += 1;
      });
      const count = $("[data-journal-count]");
      if (count) count.textContent = pluralizeRu(shown, "запись", "записи", "записей");
    });
    journalList.addEventListener("click", async (event) => {
      const button = event.target.closest("[data-journal-copy]");
      if (!button) return;
      const entry = button.closest("[data-journal-entry]");
      const text = entry?.innerText.replace(/\s*·?\s*копировать\s*$/m, "").trim() || "";
      const ok = await copyToClipboard(text);
      button.textContent = ok ? "скопировано" : "не удалось";
      setTimeout(() => {
        button.textContent = "копировать";
      }, 1500);
    });
  }
}
