import { $, $$, copyToClipboard } from "./util.js";

export function initWorkspace() {
  const workspace = $("[data-workspace]");
  if (workspace) {
    const jobId = workspace.dataset.jobId;
    let documentId = workspace.dataset.documentId;
    let tab = "preview";
    let asset = null;
    const body = $("#workspace-body");
    // The page list is re-rendered on every load, so its filter lives here.
    const filter = { text: "", warnings: false };
    const applyPageFilter = () => {
      const search = $("[data-page-search]", body);
      const checkbox = $("[data-page-warnings]", body);
      if (search) search.value = filter.text;
      if (checkbox) checkbox.checked = filter.warnings;
      const items = $$("[data-page-item]", body);
      let shown = 0;
      items.forEach((item) => {
        const visible =
          item.dataset.title.includes(filter.text.toLowerCase()) &&
          (!filter.warnings || item.dataset.hasWarnings === "1");
        item.hidden = !visible;
        if (visible) shown += 1;
      });
      const note = $("[data-page-filter-note]", body);
      if (note) {
        const active = Boolean(filter.text) || filter.warnings;
        note.hidden = !active;
        note.textContent = shown ? `Показано ${shown} из ${items.length}` : "Ничего не найдено";
      }
    };
    body.addEventListener("input", (event) => {
      if (event.target.matches?.("[data-page-search]")) {
        filter.text = event.target.value.trim();
        applyPageFilter();
      }
    });
    body.addEventListener("change", (event) => {
      if (event.target.matches?.("[data-page-warnings]")) {
        filter.warnings = event.target.checked;
        applyPageFilter();
      }
    });
    const load = async () => {
      const params = new URLSearchParams({ tab });
      if (documentId) params.set("document_id", documentId);
      if (asset) params.set("asset", asset);
      body.innerHTML = await fetch(`/jobs/${jobId}/partials/workspace?${params}`).then((r) => r.text());
      applyPageFilter();
    };
    body.addEventListener("click", async (event) => {
      const docBtn = event.target.closest("[data-document]");
      if (docBtn) {
        documentId = docBtn.dataset.document;
        asset = null;
        await load();
        return;
      }
      const tabBtn = event.target.closest("[data-tab]");
      if (tabBtn) {
        tab = tabBtn.dataset.tab;
        await load();
        return;
      }
      const openBtn = event.target.closest("[data-open]");
      if (openBtn) {
        const target = openBtn.dataset.open;
        const query = new URLSearchParams({ target });
        if (documentId && (target === "pdf" || target === "markdown")) query.set("document_id", documentId);
        const label = openBtn.innerHTML;
        let result = "Открыто";
        try {
          const response = await fetch(`/api/jobs/${jobId}/open?${query}`, { method: "POST" });
          if (!response.ok) result = "Не удалось открыть";
        } catch (e) {
          result = "Не удалось открыть";
        }
        openBtn.textContent = result;
        setTimeout(() => {
          openBtn.innerHTML = label;
        }, 1800);
        return;
      }
      const copyBtn = event.target.closest("[data-copy]");
      if (copyBtn) {
        const kind = copyBtn.dataset.copy;
        let text = "";
        if (kind === "markdown") {
          text = $("#doc-markdown", body)?.content?.textContent || "";
        } else if (kind === "metadata") {
          try {
            const raw = $("#doc-metadata", body)?.textContent || "{}";
            text = JSON.stringify(JSON.parse(raw), null, 2);
          } catch (e) {
            text = "";
          }
        }
        const ok = await copyToClipboard(text);
        const original = copyBtn.innerHTML;
        copyBtn.classList.add("copy-flash");
        copyBtn.innerHTML = copyBtn.innerHTML.replace(/Копировать (Markdown|JSON)/, ok ? "Скопировано" : "Ошибка копирования");
        setTimeout(() => {
          copyBtn.innerHTML = original;
          copyBtn.classList.remove("copy-flash");
        }, 1500);
      }
    });
    // Arrow keys move between the preview / Markdown / source tabs.
    body.addEventListener("keydown", (event) => {
      const current = event.target.closest?.("[role='tab']");
      if (!current || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      const tabs = $$("[role='tab']", body);
      const index = tabs.indexOf(current);
      let next = index;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = tabs.length - 1;
      event.preventDefault();
      tab = tabs[next].dataset.tab;
      load().then(() => $(`[role='tab'][data-tab='${tab}']`, body)?.focus());
    });
    body.addEventListener("change", async (event) => {
      if (event.target.matches("[data-asset]")) {
        asset = event.target.value;
        await load();
      }
    });
    load();
  }
}
