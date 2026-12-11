import { $, pickFolder, reportError } from "./util.js";

export function initSettings() {
  $("#browse-settings-output")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const originalLabel = button.innerHTML;
    button.disabled = true;
    await pickFolder($("#settings-output-path"), $("#settings-folder-error"));
    button.disabled = false;
    button.innerHTML = originalLabel;
  });

  $("#settings-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const payload = Object.fromEntries(new FormData(form).entries());
    const status = $("#settings-status");
    const text = $("[data-status-text]", status);
    let ok = false;
    try {
      const response = await fetch("/api/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      ok = response.ok;
    } catch (e) {
      ok = false;
    }
    if (!ok) await reportError("Не удалось сохранить настройки");
    text.textContent = ok ? "Сохранено" : "Не удалось сохранить настройки";
    status.classList.toggle("text-[var(--ok)]", ok);
    status.classList.toggle("text-[var(--fail)]", !ok);
    status.hidden = false;
  });

  const formatSize = (value) => {
    let size = Math.max(Number(value) || 0, 0);
    for (const unit of ["Б", "КБ", "МБ", "ГБ"]) {
      if (size < 1024 || unit === "ГБ") return unit === "Б" ? `${Math.floor(size)} ${unit}` : `${size.toFixed(1)} ${unit}`;
      size /= 1024;
    }
    return `${size.toFixed(1)} ГБ`;
  };

  $("#clear-cache")?.addEventListener("click", async () => {
    if (!window.confirm("Очистить кэш страниц, изображений, OCR и ИИ? Следующий запуск будет медленнее.")) return;
    const status = $("#cache-status");
    try {
      const data = await fetch("/api/cache/clear", { method: "POST" }).then((r) => r.json());
      status.textContent = `Кэш очищен (осталось ${formatSize(data.cache?.bytes ?? 0)})`;
    } catch (e) {
      status.textContent = "Не удалось очистить кэш";
    }
    status.hidden = false;
  });
}
