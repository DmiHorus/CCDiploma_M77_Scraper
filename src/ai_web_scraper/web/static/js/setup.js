import { $, $$, pickFolder, pluralizeLinks, pluralizeRu, reportError, showError } from "./util.js";

let downloadedUrls = new Set();
const START_JOB_ARROW = `<svg style="width:19px;height:19px" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M5 12h14m-6-6 6 6-6 6"/></svg>`;

function updateStartLabel() {
  const btn = $("#start-job");
  if (!btn) return;
  const urls = $$("#url-list input[name='urls']").map((el) => el.value.trim()).filter(Boolean);
  const missing = urls.filter((url) => url && !downloadedUrls.has(url));
  const label = downloadedUrls.size && missing.length ? `Докачать ${pluralizeLinks(missing.length)}` : "Начать";
  btn.innerHTML = `${label} ${START_JOB_ARROW}`;
}

function applyProjectCoverage(data) {
  downloadedUrls = new Set(Array.isArray(data?.downloaded) ? data.downloaded.filter(Boolean) : []);
  updateStartLabel();
}

function filledUrlCount() {
  return $$("#url-list input[name='urls']").map((el) => el.value.trim()).filter(Boolean).length;
}

function urlIdentity(value) {
  return (value || "").trim();
}

function duplicateUrlStats() {
  const inputs = $$("#url-list input[name='urls']");
  const seen = new Map();
  let duplicates = 0;
  let invalid = 0;
  let fresh = 0;
  let known = 0;
  inputs.forEach((input) => {
    const key = urlIdentity(input.value);
    const row = input.closest(".url-row");
    const hint = row?.querySelector("[data-dup-hint]");
    const status = row?.querySelector("[data-url-status]");
    const isDup = Boolean(key && seen.has(key));
    const isInvalid = Boolean(key && !isHttpUrl(key));
    input.classList.toggle("url-input-duplicate", isDup);
    if (isDup || isInvalid) input.setAttribute("aria-invalid", "true");
    else input.removeAttribute("aria-invalid");
    if (hint) hint.hidden = !isDup;
    let label = "";
    let tone = "";
    if (key && !isDup) {
      if (isInvalid) {
        label = "Некорректная ссылка: нужен адрес вида https://…";
        tone = "text-[var(--fail)]";
      } else if (downloadedUrls.has(key)) {
        label = "✓ скачана";
        tone = "text-[var(--ok)]";
      } else if (downloadedUrls.size) {
        label = "новая";
        tone = "text-[var(--accent-strong)]";
      }
    }
    if (status) {
      status.hidden = !label;
      status.textContent = label;
      status.className = `mt-1 text-xs ${tone}`;
    }
    if (!key) return;
    if (isDup) {
      duplicates += 1;
      return;
    }
    seen.set(key, input);
    if (isInvalid) invalid += 1;
    else if (downloadedUrls.has(key)) known += 1;
    else fresh += 1;
  });
  return { unique: seen.size, duplicates, invalid, fresh, known, filled: filledUrlCount() };
}

function updateStartSummary(stats) {
  const el = $("[data-start-summary]");
  if (!el) return;
  el.classList.remove("text-[var(--fail)]");
  if (stats.invalid) {
    el.textContent = `Исправьте ссылки, которые не похожи на адрес (${stats.invalid}) — иначе запуск невозможен.`;
    el.classList.add("text-[var(--fail)]");
    return;
  }
  if (!stats.unique) {
    el.textContent = "";
    return;
  }
  if (stats.known) {
    el.textContent = stats.fresh
      ? `Новых: ${stats.fresh}, уже скачано: ${stats.known} — будет обработано ${stats.fresh}.`
      : `Все ${pluralizeLinks(stats.known)} уже скачаны — запуск ничего не загрузит заново.`;
    return;
  }
  el.textContent = `Будет обработано ${pluralizeLinks(stats.unique)}.`;
}

function updateUrlCount() {
  const stats = duplicateUrlStats();
  const counter = $("[data-url-count]");
  const rows = $$("#url-list .url-row").length;
  if (counter) {
    if (stats.duplicates) {
      counter.textContent = `${pluralizeLinks(stats.unique)} · ${pluralizeRu(stats.duplicates, "повтор", "повтора", "повторов")}`;
      counter.classList.add("text-[var(--fail)]");
      counter.classList.remove("text-[var(--text-muted)]");
    } else {
      counter.textContent = pluralizeLinks(stats.filled || rows);
      counter.classList.remove("text-[var(--fail)]");
      counter.classList.add("text-[var(--text-muted)]");
    }
  }
  updateStartLabel();
  updateStartSummary(stats);
  scheduleAutosave();
  return stats;
}

function collectUrls(form) {
  const fields = $$("input[name='urls']", form).map((el) => el.value.trim()).filter(Boolean);
  const pasted = ($("#url-paste")?.value || "")
    .split(/\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"));
  return [...fields, ...pasted];
}

function sanitizePastedUrl(raw) {
  const line = (raw || "").replace(/^\uFEFF/, "").trim().split(/\r?\n/)[0].trim();
  return line.replace(/^<|>$/g, "").trim();
}

function insertPastedUrl(input, raw) {
  const url = sanitizePastedUrl(raw);
  if (!url) return false;
  const start = input.selectionStart ?? input.value.length;
  const end = input.selectionEnd ?? input.value.length;
  input.value = `${input.value.slice(0, start)}${url}${input.value.slice(end)}`;
  const cursor = start + url.length;
  input.setSelectionRange(cursor, cursor);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  return true;
}

function addUrlRow(value = "", { focus = false } = {}) {
  const row = document.createElement("div");
  row.className = "url-row flex gap-2 items-start";
  row.innerHTML = `
    <div class="flex-1">
      <input type="text" inputmode="url" autocomplete="url" name="urls" placeholder="https://example.com/lesson" value="${value.replace(/"/g, "&quot;")}"
        class="w-full rounded-lg border border-[var(--border)] bg-[var(--surface-2)] px-3.5 py-2.5 text-sm placeholder:text-[var(--text-faint)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] focus:border-transparent transition">
      <p data-dup-hint hidden class="mt-1 text-xs text-[var(--fail)]">Эта ссылка уже есть в списке проекта</p>
      <p data-url-status hidden class="mt-1 text-xs"></p>
    </div>
    <div class="flex gap-1 shrink-0">
      <button type="button" data-url-up title="Переместить вверх" class="grid place-items-center h-9 w-9 rounded-lg border border-[var(--border)] text-[var(--text-faint)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors">
        <svg style="width:15px;height:15px" viewBox="0 0 24 24"><use href="#i-up"/></svg>
      </button>
      <button type="button" data-url-down title="Переместить вниз" class="grid place-items-center h-9 w-9 rounded-lg border border-[var(--border)] text-[var(--text-faint)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors">
        <svg style="width:15px;height:15px" viewBox="0 0 24 24"><use href="#i-down"/></svg>
      </button>
      <button type="button" data-url-remove title="Удалить" class="grid place-items-center h-9 w-9 rounded-lg border border-[var(--border)] text-[var(--text-faint)] hover:text-[var(--fail)] hover:border-[var(--fail)]/40 transition-colors">
        <svg style="width:15px;height:15px" viewBox="0 0 24 24"><use href="#i-trash"/></svg>
      </button>
    </div>`;
  $("#url-list").appendChild(row);
  updateUrlCount();
  const field = row.querySelector("input[name='urls']");
  if (focus && field) {
    field.focus();
    field.select();
  }
}

const DRAFT_KEY = "scraper-draft-v1";

function readDraft() {
  try {
    return JSON.parse(sessionStorage.getItem(DRAFT_KEY) || "null");
  } catch (e) {
    return null;
  }
}

function formatFlags() {
  return {
    save_html: Boolean($("#fmt-html")?.checked),
    save_json: Boolean($("#fmt-json")?.checked),
    save_markdown: Boolean($("#fmt-md")?.checked),
    save_pdf: Boolean($("#fmt-pdf")?.checked),
  };
}

function setFormatFlags(flags) {
  if (!flags) return;
  if ($("#fmt-html") && flags.save_html != null) $("#fmt-html").checked = Boolean(flags.save_html);
  if ($("#fmt-json") && flags.save_json != null) $("#fmt-json").checked = Boolean(flags.save_json);
  if ($("#fmt-md") && flags.save_markdown != null) $("#fmt-md").checked = Boolean(flags.save_markdown);
  if ($("#fmt-pdf") && flags.save_pdf != null) $("#fmt-pdf").checked = Boolean(flags.save_pdf);
}

function knownProjectNames() {
  const picker = $("#existing-project-picker");
  if (!picker) return [];
  return [...picker.options].map((option) => option.value).filter(Boolean);
}

function clearProjectPages() {
  downloadedUrls = new Set();
  replaceUrlRows([]);
  const paste = $("#url-paste");
  if (paste) paste.value = "";
  lastSavedKey = "";
  setSaveStatus("Новый проект: добавьте ссылки — список сохранится автоматически.");
  updateStartLabel();
}

let committedProjectName = "";

function setProjectNameField(name) {
  const input = $("#project-name-input");
  if (input) input.value = name || "";
  const picker = $("#existing-project-picker");
  if (!picker) return;
  const label = name || "";
  if (label && ![...picker.options].some((option) => option.value === label)) {
    const option = document.createElement("option");
    option.value = label;
    option.textContent = label;
    picker.appendChild(option);
  }
  picker.value = label;
}

function markSidebarActive(name) {
  const list = $("#project-list");
  if (!list) return;
  list.dataset.activeProject = name || "";
  $$(".sidebar-project", list).forEach((row) => {
    const link = row.querySelector("[data-sidebar-project]");
    row.classList.toggle("is-active", Boolean(name) && link?.dataset.sidebarProject === name);
  });
}

export async function loadProjectIntoForm(form, name) {
  if (!form || !name) return;
  committedProjectName = name;
  setProjectNameField(name);
  markSidebarActive(name);
  const error = $("#form-error");
  try {
    const response = await fetch(`/api/projects?name=${encodeURIComponent(name)}`);
    const data = await response.json();
    if (!response.ok) {
      const text = data.detail || "Не удалось загрузить страницы проекта";
      showError(error, text);
      await reportError(text, { detail: JSON.stringify(data) });
      return;
    }
    const urls = Array.isArray(data.urls) ? data.urls.filter(Boolean) : [];
    if (urls.length) {
      replaceUrlRows(urls);
      const paste = $("#url-paste");
      if (paste) paste.value = "";
    }
    applyProjectCoverage(data);
    if (data.locked) {
      lastSavedKey = JSON.stringify({ name, urls });
      const extra = data.downloaded_count
        ? ` · на диске ${data.downloaded_count}, не скачано ${data.missing_count}`
        : "";
      setSaveStatus(`Проект открыт: ${pluralizeLinks(data.count)}${extra}. Изменения сохраняются автоматически.`, "ok");
    } else if (urls.length) {
      lastSavedKey = "";
      setSaveStatus(`Собрано из прошлых запусков: ${pluralizeLinks(data.count)}. Список сохранится автоматически.`);
    } else {
      lastSavedKey = "";
      setSaveStatus("У проекта пока нет ссылок. Добавьте их — список сохранится автоматически.");
    }
    updateUrlCount();
    saveDraft(form);
  } catch (err) {
    const text = "Ошибка сети — не удалось загрузить страницы проекта";
    showError(error, text);
    await reportError(text);
  }
}

function commitProjectName(form) {
  const input = $("#project-name-input");
  if (!input) return;
  const name = input.value.trim();
  input.value = name;
  if (name === committedProjectName) {
    if (form) saveDraft(form);
    scheduleAutosave();
    return;
  }
  const previous = committedProjectName;
  committedProjectName = name;
  if (name && knownProjectNames().includes(name)) {
    loadProjectIntoForm(form, name);
    return;
  }
  const picker = $("#existing-project-picker");
  if (picker) picker.value = "";
  // Naming a fresh form keeps the links typed so far; switching an opened
  // project to a different new name starts that project from scratch.
  if (previous) clearProjectPages();
  if (form) saveDraft(form);
  scheduleAutosave();
}

function saveDraft(form) {
  const formats = formatFlags();
  const projectName = (form.project_name?.value || "").trim();
  const draft = {
    urls: projectName ? $$("input[name='urls']", form).map((el) => el.value) : [],
    paste: projectName ? ($("#url-paste")?.value || "") : "",
    output_path: form.output_path?.value || "",
    project_name: projectName,
    browser: form.browser?.value,
    ocr: form.ocr?.value,
    vision: form.vision?.value,
    language: form.language?.value,
    storage_state: form.storage_state?.value || "",
    ...formats,
  };
  try {
    sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
  } catch (e) {}
}

function applyDraftSettings(form, draft) {
  if (!draft) return;
  if (form.output_path && draft.output_path) form.output_path.value = draft.output_path;
  ["browser", "ocr", "vision", "language", "storage_state"].forEach((name) => {
    if (form[name] && draft[name] != null) form[name].value = draft[name];
  });
  setFormatFlags(draft);
}

function startBlankProject(form) {
  const picker = $("#existing-project-picker");
  if (picker) picker.value = "";
  const input = $("#project-name-input");
  if (input) input.value = "";
  committedProjectName = "";
  clearProjectPages();
  if (form) saveDraft(form);
}

function applyDraft(form, draft) {
  if (!draft) return;
  applyDraftSettings(form, draft);
  const name = (draft.project_name || "").trim();
  if (!name) {
    startBlankProject(form);
    applyDraftSettings(form, draft);
    return;
  }
  if (form.project_name) form.project_name.value = name;
  committedProjectName = name;
  const urls = Array.isArray(draft.urls) ? draft.urls.map((item) => item.trim()).filter(Boolean) : [];
  replaceUrlRows(urls);
  if ($("#url-paste")) $("#url-paste").value = draft.paste || "";
  updateUrlCount();
}

function resetJobForm(form) {
  form.reset();
  committedProjectName = (form.project_name?.value || "").trim();
  const list = $("#url-list");
  if (list) {
    list.innerHTML = "";
    addUrlRow();
  }
  $$("details", form).forEach((el) => {
    el.open = false;
  });
  const error = $("#form-error");
  if (error) error.hidden = true;
  try {
    sessionStorage.removeItem(DRAFT_KEY);
  } catch (e) {}
  lastSavedKey = "";
  updateUrlCount();
}

function setSaveStatus(text, state = "idle") {
  const status = $("#pages-save-status");
  if (!status) return;
  status.textContent = text;
  status.classList.toggle("text-[var(--ok)]", state === "ok");
  status.classList.toggle("text-[var(--fail)]", state === "error");
  status.classList.toggle("text-[var(--text-faint)]", state === "idle" || state === "saving");
}

// --- Automatic saving of the project's page list --------------------------
// The list is stored on the server (projects.json) whenever it is valid, so
// there is no separate "lock" step; starting a job flushes any pending save.
let lastSavedKey = "";
let autosaveTimer = null;
let autosaveInFlight = null;

function isHttpUrl(value) {
  return /^https?:\/\/[^\s/$.?#][^\s]*$/i.test(value);
}

function currentAutosavePayload() {
  const name = ($("#project-name-input")?.value || "").trim();
  const urls = $$("#url-list input[name='urls']").map((el) => el.value.trim()).filter(Boolean);
  if (!name || !urls.length) return null;
  if (new Set(urls).size !== urls.length || !urls.every(isHttpUrl)) return null;
  return { name, urls };
}

function scheduleAutosave() {
  if (!$("#job-form")) return;
  window.clearTimeout(autosaveTimer);
  autosaveTimer = window.setTimeout(() => {
    autosaveProject();
  }, 700);
}

async function autosaveProject() {
  window.clearTimeout(autosaveTimer);
  if (autosaveInFlight) await autosaveInFlight;
  const payload = currentAutosavePayload();
  if (!payload) return;
  const key = JSON.stringify(payload);
  if (key === lastSavedKey) return;
  setSaveStatus("Сохраняю список…", "saving");
  autosaveInFlight = (async () => {
    try {
      const response = await fetch("/api/projects/lock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) {
        const text = data.detail || "Не удалось сохранить список страниц";
        setSaveStatus(text, "error");
        await reportError(text, { detail: JSON.stringify(data) });
        return;
      }
      lastSavedKey = key;
      applyProjectCoverage(data);
      const extra = data.downloaded_count
        ? ` · на диске ${data.downloaded_count}, не скачано ${data.missing_count}`
        : "";
      setSaveStatus(`Список сохранён автоматически: ${pluralizeLinks(data.count)}${extra}.`, "ok");
    } catch (err) {
      setSaveStatus("Ошибка сети — список не сохранён. Он будет сохранён при запуске.", "error");
      await reportError("Ошибка сети — не удалось сохранить список страниц");
    }
  })();
  await autosaveInFlight;
  autosaveInFlight = null;
}

function replaceUrlRows(urls) {
  const list = $("#url-list");
  if (!list) return;
  list.innerHTML = "";
  const items = urls.filter(Boolean);
  if (!items.length) addUrlRow();
  else items.forEach((url) => addUrlRow(url));
}

export function initSetup() {
  $$("[data-back]").forEach((button) => {
    button.addEventListener("click", () => {
      if (window.history.length > 1) {
        window.history.back();
        return;
      }
      window.location.href = button.dataset.backFallback || "/";
    });
  });

  const form = $("#job-form");
  if (form) {
    updateUrlCount();
    const params = new URLSearchParams(location.search);
    const restoreDraft = params.get("restore") === "1";
    const namedProject = params.get("project");
    const draft = readDraft();
    if (draft) applyDraftSettings(form, draft);
    $("#existing-project-picker")?.addEventListener("change", async (event) => {
      const value = event.target.value;
      if (!value) return;
      await loadProjectIntoForm(form, value);
      if (location.pathname === "/") {
        history.replaceState(null, "", `/?project=${encodeURIComponent(value)}`);
      }
    });
    if (namedProject) {
      loadProjectIntoForm(form, namedProject);
    } else if (restoreDraft && draft) {
      applyDraft(form, draft);
    } else {
      startBlankProject(form);
      if (draft) applyDraftSettings(form, draft);
    }
    form.addEventListener("input", () => {
      saveDraft(form);
      updateUrlCount();
    });
    form.addEventListener("change", () => {
      saveDraft(form);
      updateUrlCount();
    });
    committedProjectName = (form.project_name?.value || "").trim();
    $("#project-name-input")?.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      commitProjectName(form);
    });
    $("#project-name-input")?.addEventListener("blur", () => commitProjectName(form));
    $("#clear-form")?.addEventListener("click", () => resetJobForm(form));
    $("#add-url")?.addEventListener("click", () => {
      addUrlRow("", { focus: true });
    });
    $("#url-list")?.addEventListener("paste", (event) => {
      const input = event.target.closest?.("input[name='urls']");
      if (!input) return;
      const raw = event.clipboardData?.getData("text") ?? "";
      if (!raw) return;
      event.preventDefault();
      insertPastedUrl(input, raw);
    });
    $("#url-list")?.addEventListener("click", (event) => {
      const row = event.target.closest(".url-row");
      if (!row) return;
      if (event.target.closest("[data-url-up]")) {
        row.previousElementSibling?.before(row);
        updateUrlCount();
      }
      if (event.target.closest("[data-url-down]")) {
        row.nextElementSibling?.after(row);
        updateUrlCount();
      }
      if (event.target.closest("[data-url-remove]") && $$(".url-row").length > 1) {
        row.remove();
        updateUrlCount();
      }
    });
    $("#url-file")?.addEventListener("change", async (event) => {
      const file = event.target.files?.[0];
      if (!file) return;
      const text = await file.text();
      for (const line of text.split(/\n/)) {
        const url = line.trim();
        if (!url || url.startsWith("#")) continue;
        addUrlRow(url);
      }
    });
    $("#browse-output-path")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const originalLabel = button.innerHTML;
      button.disabled = true;
      button.classList.add("opacity-70", "cursor-wait");
      button.innerHTML = "Открываем диалог…";
      await pickFolder($("#output-path-input"), $("#form-error"));
      saveDraft(form);
      button.disabled = false;
      button.classList.remove("opacity-70", "cursor-wait");
      button.innerHTML = originalLabel;
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const error = $("#form-error");
      error.hidden = true;
      const submitBtn = form.querySelector("button[type='submit']");
      const submitLabel = submitBtn?.innerHTML;
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.classList.add("opacity-70", "cursor-wait");
        submitBtn.innerHTML = "Запуск…";
      }
      const stats = updateUrlCount();
      const restoreSubmit = () => {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.classList.remove("opacity-70", "cursor-wait");
          submitBtn.innerHTML = submitLabel;
        }
      };
      if (stats.duplicates) {
        const text = "Уберите повторяющиеся ссылки (выделены красным) и повторите запуск.";
        showError(error, text);
        await reportError(text);
        restoreSubmit();
        return;
      }
      if (stats.invalid) {
        const text = "Некоторые ссылки не похожи на адрес (https://…). Исправьте их и повторите запуск.";
        showError(error, text);
        restoreSubmit();
        return;
      }
      await autosaveProject();
      const formats = formatFlags();
      if (!formats.save_html && !formats.save_json && !formats.save_markdown && !formats.save_pdf) {
        const text = "Выберите хотя бы один формат вывода: HTML, JSON, MD или PDF.";
        showError(error, text);
        await reportError(text);
        restoreSubmit();
        return;
      }
      const urls = collectUrls(form);
      const body = {
        urls,
        output_path: form.output_path.value,
        options: {
          browser: form.browser.value,
          ocr: form.ocr.value,
          vision: form.vision.value,
          language: form.language.value,
          storage_state: form.storage_state.value || null,
          project_name: form.project_name.value || null,
          ...formats,
        },
        username: form.username?.value || null,
        password: form.password?.value || null,
      };
      let response, data;
      try {
        response = await fetch("/api/jobs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        data = await response.json();
      } catch (err) {
        response = null;
        data = { detail: "Ошибка сети — не удалось подключиться к серверу" };
      }
      if (!response || !response.ok) {
        const text = data.detail || "Не удалось запустить задачу";
        showError(error, text);
        await reportError(text, { detail: JSON.stringify(data) });
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.classList.remove("opacity-70", "cursor-wait");
          submitBtn.innerHTML = submitLabel;
        }
        return;
      }
      saveDraft(form);
      window.location.href = `/jobs/${data.job_id}`;
    });
  }
}
