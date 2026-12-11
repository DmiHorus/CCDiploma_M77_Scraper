export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.focus();
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch (fallbackErr) {
      return false;
    }
  }
}

export function pluralizeRu(count, one, few, many) {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return `${count} ${one}`;
  if ([2, 3, 4].includes(mod10) && ![12, 13, 14].includes(mod100)) return `${count} ${few}`;
  return `${count} ${many}`;
}

export function pluralizeLinks(count) {
  return pluralizeRu(count, "ссылка", "ссылки", "ссылок");
}

// Show `text` in an error element; it may wrap the message in `.error-text`.
export function showError(el, text) {
  if (!el) return;
  el.hidden = false;
  const span = el.querySelector(".error-text");
  (span || el).textContent = text;
}

export async function reportError(message, extra = {}) {
  try {
    await fetch("/api/journal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, source: "ui", path: location.pathname, ...extra }),
    });
  } catch (e) {}
}

export async function pickFolder(input, errorEl) {
  try {
    const response = await fetch("/api/pick-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial_dir: input?.value || null }),
    });
    const data = await response.json();
    if (!response.ok) {
      const text = data.detail || "Не удалось открыть диалог выбора папки";
      showError(errorEl, text);
      await reportError(text, { detail: JSON.stringify(data) });
      return;
    }
    if (data.path && input) input.value = data.path;
  } catch (err) {
    const text = "Ошибка сети — не удалось подключиться к серверу";
    showError(errorEl, text);
    await reportError(text);
  }
}
