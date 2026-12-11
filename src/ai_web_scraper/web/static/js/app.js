(() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  const themeToggle = $("#theme-toggle");
  if (themeToggle) {
    themeToggle.addEventListener("click", () => {
      const isLight = document.documentElement.classList.toggle("theme-light");
      try {
        localStorage.setItem("scraper-theme", isLight ? "light" : "dark");
      } catch (e) {}
    });
  }

  async function copyToClipboard(text) {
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

  function pluralizeRu(count, one, few, many) {
    const mod10 = count % 10;
    const mod100 = count % 100;
    if (mod10 === 1 && mod100 !== 11) return `${count} ${one}`;
    if ([2, 3, 4].includes(mod10) && ![12, 13, 14].includes(mod100)) return `${count} ${few}`;
    return `${count} ${many}`;
  }

  function pluralizeLinks(count) {
    return pluralizeRu(count, "ссылка", "ссылки", "ссылок");
  }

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

  async function loadProjectIntoForm(form, name) {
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
        if (error) {
          error.hidden = false;
          const span = error.querySelector(".error-text");
          if (span) span.textContent = text;
          else error.textContent = text;
        }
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
      if (error) {
        error.hidden = false;
        const span = error.querySelector(".error-text");
        if (span) span.textContent = text;
        else error.textContent = text;
      }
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

  async function reportError(message, extra = {}) {
    try {
      await fetch("/api/journal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, source: "ui", path: location.pathname, ...extra }),
      });
    } catch (e) {}
  }

  async function pickFolder(input, errorEl) {
    try {
      const response = await fetch("/api/pick-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initial_dir: input?.value || null }),
      });
      const data = await response.json();
      if (!response.ok) {
        const text = data.detail || "Не удалось открыть диалог выбора папки";
        if (errorEl) {
          errorEl.hidden = false;
          const span = errorEl.querySelector(".error-text");
          if (span) span.textContent = text;
          else errorEl.textContent = text;
        }
        await reportError(text, { detail: JSON.stringify(data) });
        return;
      }
      if (data.path && input) input.value = data.path;
    } catch (err) {
      const text = "Ошибка сети — не удалось подключиться к серверу";
      if (errorEl) {
        errorEl.hidden = false;
        const span = errorEl.querySelector(".error-text");
        if (span) span.textContent = text;
        else errorEl.textContent = text;
      }
      await reportError(text);
    }
  }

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
        error.hidden = false;
        const span = error.querySelector(".error-text");
        const text = "Уберите повторяющиеся ссылки (выделены красным) и повторите запуск.";
        if (span) span.textContent = text;
        else error.textContent = text;
        await reportError(text);
        restoreSubmit();
        return;
      }
      if (stats.invalid) {
        error.hidden = false;
        const span = error.querySelector(".error-text");
        const text = "Некоторые ссылки не похожи на адрес (https://…). Исправьте их и повторите запуск.";
        if (span) span.textContent = text;
        else error.textContent = text;
        restoreSubmit();
        return;
      }
      await autosaveProject();
      const formats = formatFlags();
      if (!formats.save_html && !formats.save_json && !formats.save_markdown && !formats.save_pdf) {
        error.hidden = false;
        const span = error.querySelector(".error-text");
        const text = "Выберите хотя бы один формат вывода: HTML, JSON, MD или PDF.";
        if (span) span.textContent = text;
        else error.textContent = text;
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
        error.hidden = false;
        const span = error.querySelector(".error-text");
        if (span) span.textContent = text;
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

  const jobPage = $("[data-job-page]");
  if (jobPage) {
    const jobId = jobPage.dataset.jobId;
    const root = $("#progress-root");
    const source = new EventSource(`/api/jobs/${jobId}/events`);
    let lastEventAt = Date.now();
    let lastActivity = "";
    let stopped = false;
    const formatElapsed = (startedAt) => {
      const start = Date.parse(startedAt);
      if (!Number.isFinite(start)) return "—";
      const seconds = Math.max(0, Math.floor((Date.now() - start) / 1000));
      const minutes = Math.floor(seconds / 60);
      const rest = seconds % 60;
      if (minutes === 0) return pluralizeRu(rest, "секунда", "секунды", "секунд");
      return `${pluralizeRu(minutes, "минута", "минуты", "минут")} ${pluralizeRu(rest, "секунда", "секунды", "секунд")}`;
    };
    const tickLive = () => {
      const clock = $("[data-job-elapsed]", root);
      const startedAt = clock?.dataset.startedAt;
      const text = $("[data-elapsed-text]", root);
      if (clock && startedAt && text) text.textContent = formatElapsed(startedAt);
      const track = $("[data-progress-track]", root);
      const idle = $("[data-idle-note]", root);
      const active = track?.dataset.jobActive === "1";
      const quietMs = Date.now() - lastEventAt;
      if (track) track.classList.toggle("is-waiting", Boolean(active && quietMs > 2000));
      if (idle) {
        const live = (idle.dataset.liveActivity || "").trim();
        if (live) {
          idle.textContent = live;
          idle.title = live;
        } else if (active) {
          idle.textContent = "Идёт обработка";
          idle.title = "Идёт обработка";
        } else {
          idle.textContent = "\u00a0";
          idle.title = "";
        }
      }
    };
    // The credentials form lives inside the re-rendered card. Replacing it
    // while the user is typing would wipe their input, so hold off then.
    const isEditingCredentials = () => {
      const credentials = $("#credentials-form", root);
      if (!credentials) return false;
      if (credentials.contains(document.activeElement)) return true;
      return $$("input", credentials).some((input) => input.type !== "checkbox" && input.value !== "");
    };
    const refresh = async (fromEvent = false) => {
      if (isEditingCredentials()) return;
      const html = await fetch(`/jobs/${jobId}/partials/progress`).then((r) => r.text());
      if (isEditingCredentials()) return;
      // Re-rendering must not undo what the user did to the page list.
      const listBefore = $("[data-page-list]", root);
      const userToggled = listBefore?.dataset.userToggled === "1";
      const wasOpen = listBefore?.open;
      const scrollTop = $("ol", listBefore || document.createElement("div"))?.scrollTop || 0;
      root.innerHTML = html;
      const listAfter = $("[data-page-list]", root);
      if (listAfter) {
        if (userToggled) {
          listAfter.dataset.userToggled = "1";
          listAfter.open = Boolean(wasOpen);
        }
        const rows = $("ol", listAfter);
        if (rows) rows.scrollTop = scrollTop;
      }
      const activity = $("[data-job-activity]", root)?.textContent || "";
      if (fromEvent || activity !== lastActivity) {
        lastEventAt = Date.now();
        lastActivity = activity;
      }
      tickLive();
    };
    root.addEventListener(
      "toggle",
      (event) => {
        if (event.target?.matches?.("[data-page-list]")) event.target.dataset.userToggled = "1";
      },
      true,
    );
    source.addEventListener("job_completed", () => {
      stopped = true;
      source.close();
      rememberCompletedJob(jobId);
      playDoneChime();
      window.location.reload();
    });
    source.addEventListener("job_failed", () => {
      stopped = true;
      source.close();
      refresh(true);
    });
    source.addEventListener("job_cancelled", () => {
      stopped = true;
      source.close();
      refresh(true);
    });
    source.onmessage = () => refresh(true);
    source.addEventListener("stage_progress", () => refresh(true));
    source.addEventListener("warning", () => refresh(true));
    source.addEventListener("credentials_required", () => refresh(true));
    const liveTimer = window.setInterval(() => {
      if (stopped) {
        window.clearInterval(liveTimer);
        return;
      }
      tickLive();
      // SSE drives updates; poll only as a fallback when the stream is down
      // or has been silent for a while.
      const streamHealthy = source.readyState === EventSource.OPEN;
      if (!streamHealthy || Date.now() - lastEventAt > 5000) refresh(false);
    }, 1000);
    $("#cancel-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      await fetch(`/api/jobs/${jobId}/cancel`, { method: "POST" });
      await refresh();
    });
    root.addEventListener("change", (event) => {
      const toggle = event.target.closest("[data-toggle-password]");
      if (!toggle) return;
      const field = $("#credentials-form input[name='password']", root);
      if (field) field.type = toggle.checked ? "text" : "password";
    });
    root.addEventListener("submit", async (event) => {
      const resumeForm = event.target.closest("#resume-form");
      if (resumeForm) {
        event.preventDefault();
        const response = await fetch(`/api/jobs/${jobId}/resume`, { method: "POST" });
        if (response.ok) {
          window.location.reload();
        }
        return;
      }
      const form = event.target.closest("#credentials-form");
      if (!form) return;
      event.preventDefault();
      const errorEl = $("#credentials-error", root);
      if (errorEl) errorEl.hidden = true;
      const submitBtn = form.querySelector("button[type='submit']");
      const originalLabel = submitBtn?.textContent;
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "Вход…";
      }
      let response, data;
      try {
        response = await fetch(`/api/jobs/${jobId}/credentials`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username: form.username.value, password: form.password.value }),
        });
        data = await response.json();
      } catch (err) {
        response = null;
        data = { detail: "Ошибка сети — не удалось подключиться к серверу" };
      }
      if (!response || !response.ok) {
        const text = data.detail || "Не удалось отправить данные для входа";
        await reportError(text, { job_id: jobId, detail: JSON.stringify(data) });
        if (errorEl) {
          errorEl.hidden = false;
          errorEl.textContent = text;
        }
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = originalLabel;
        }
        return;
      }
      await refresh();
    });
  }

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
      if (count) count.textContent = `${shown} записей`;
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

  const DONE_STATUSES = new Set(["COMPLETED", "COMPLETED_WITH_WARNINGS"]);
  const CHIME_KEY = "scraper-done-chime-v1";

  function readNotifiedJobs() {
    try {
      return new Set(JSON.parse(sessionStorage.getItem(CHIME_KEY) || "[]"));
    } catch (e) {
      return new Set();
    }
  }

  function writeNotifiedJobs(ids) {
    try {
      sessionStorage.setItem(CHIME_KEY, JSON.stringify([...ids]));
    } catch (e) {}
  }

  function rememberCompletedJob(jobId) {
    if (!jobId) return;
    const notified = readNotifiedJobs();
    notified.add(jobId);
    writeNotifiedJobs(notified);
  }

  const CHIME_ENABLED_KEY = "scraper-chime-enabled";

  function chimeEnabled() {
    try {
      return localStorage.getItem(CHIME_ENABLED_KEY) !== "0";
    } catch (e) {
      return true;
    }
  }

  const chimeToggle = $("#chime-enabled");
  if (chimeToggle) {
    chimeToggle.checked = chimeEnabled();
    chimeToggle.addEventListener("change", () => {
      try {
        localStorage.setItem(CHIME_ENABLED_KEY, chimeToggle.checked ? "1" : "0");
      } catch (e) {}
    });
  }

  function playDoneChime() {
    if (!chimeEnabled()) return;
    try {
      const ctx = new AudioContext();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(523.25, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(659.25, ctx.currentTime + 0.16);
      gain.gain.setValueAtTime(0.0001, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.06, ctx.currentTime + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.5);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.55);
    } catch (e) {}
  }

  function sidebarHref(item) {
    if ($("#job-form")) return `/?project=${encodeURIComponent(item.name)}`;
    if (item.job_id) return `/jobs/${item.job_id}`;
    return `/?project=${encodeURIComponent(item.name)}`;
  }

  const STATUS_LABELS = {
    PENDING: "В очереди",
    RUNNING: "Выполняется",
    AWAITING_CREDENTIALS: "Ожидает вход",
    COMPLETED: "Завершено",
    COMPLETED_WITH_WARNINGS: "Завершено с предупреждениями",
    FAILED: "Ошибка",
    CANCELLED: "Отменено",
    INTERRUPTED: "Прервано",
  };

  function renderSidebar(projects) {
    const list = $("#project-list");
    if (!list) return;
    const active = list.dataset.activeProject || "";
    if (!projects.length) {
      list.innerHTML = `<li data-empty-projects class="text-sm text-[var(--text-faint)] px-1">Пока нет проектов</li>`;
      return;
    }
    list.innerHTML = projects.map((item) => {
      const status = (item.status || "PENDING").toLowerCase();
      const doneClass = item.status === "COMPLETED" ? " is-done" : item.status === "COMPLETED_WITH_WARNINGS" ? " is-done-warn" : "";
      const activeClass = item.name === active ? " is-active" : "";
      const jobId = item.job_id || "";
      return `<li class="shrink-0 lg:shrink">
        <div class="sidebar-project${activeClass}${doneClass}">
          <a title="${STATUS_LABELS[item.status] || ""}" href="${sidebarHref(item)}" data-sidebar-project="${item.name.replace(/"/g, "&quot;")}" data-sidebar-status="${item.status || ""}" data-sidebar-job="${jobId}" class="sidebar-project-link">
            <span class="status-dot status-${status} sidebar-project-mark"></span>
            <span class="sidebar-project-name truncate"></span>
            <span class="sr-only">${STATUS_LABELS[item.status] ? "— " + STATUS_LABELS[item.status] : ""}</span>
          </a>
          <button type="button" class="sidebar-project-close" data-close-project="${item.name.replace(/"/g, "&quot;")}" title="Закрыть проект" aria-label="Закрыть проект">
            <svg style="width:12px;height:12px" viewBox="0 0 24 24"><use href="#i-x"/></svg>
          </button>
        </div>
      </li>`;
    }).join("");
    $$("[data-sidebar-project]", list).forEach((link, index) => {
      const name = projects[index]?.name || "";
      const label = link.querySelector(".sidebar-project-name");
      if (label) label.textContent = name;
    });
    $$("[data-close-project]", list).forEach((button, index) => {
      const name = projects[index]?.name || "";
      button.setAttribute("aria-label", `Закрыть проект ${name}`);
    });
  }

  function updateProcessCrumbs(projects) {
    const nav = $(".process-crumbs");
    if (!nav) return;
    const active = $("#project-list")?.dataset.activeProject || "";
    const item = projects.find((entry) => entry.name === active) || projects[0];
    if (!item?.job_id) return;
    const done = DONE_STATUSES.has(item.status);
    const processHref = done ? `/jobs/${item.job_id}?progress=1` : `/jobs/${item.job_id}`;
    const resultHref = done ? `/jobs/${item.job_id}` : "";
    const crumbs = $$(".process-crumb", nav);
    const process = crumbs[1];
    const result = crumbs[2];
    const promote = (node, href) => {
      if (!node || node.tagName === "A") {
        if (node && href) node.setAttribute("href", href);
        node?.classList.remove("is-disabled");
        return;
      }
      const link = document.createElement("a");
      link.href = href;
      link.className = node.className.replace("is-disabled", "").trim();
      link.textContent = node.textContent;
      node.replaceWith(link);
    };
    if (process) promote(process, processHref);
    if (result && resultHref) promote(result, resultHref);
  }

  async function refreshSidebar({ chime = false, seed = false } = {}) {
    let data;
    try {
      data = await fetch("/api/projects/sidebar").then((response) => response.json());
    } catch (e) {
      return;
    }
    const projects = Array.isArray(data.projects) ? data.projects : [];
    const notified = readNotifiedJobs();
    for (const item of projects) {
      if (!DONE_STATUSES.has(item.status) || !item.job_id) continue;
      if (seed) {
        notified.add(item.job_id);
        continue;
      }
      if (chime && !notified.has(item.job_id)) {
        playDoneChime();
        notified.add(item.job_id);
      }
    }
    writeNotifiedJobs(notified);
    renderSidebar(projects);
    updateProcessCrumbs(projects);
  }

  const projectList = $("#project-list");
  if (projectList) {
    projectList.addEventListener("click", async (event) => {
      const formEl = $("#job-form");
      const link = event.target.closest("[data-sidebar-project]");
      if (link && formEl && !event.target.closest("[data-close-project]")) {
        event.preventDefault();
        const name = link.dataset.sidebarProject;
        if (!name) return;
        await loadProjectIntoForm(formEl, name);
        history.replaceState(null, "", `/?project=${encodeURIComponent(name)}`);
        return;
      }
      const button = event.target.closest("[data-close-project]");
      if (!button) return;
      event.preventDefault();
      event.stopPropagation();
      const name = button.dataset.closeProject;
      try {
        await fetch("/api/projects/close", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name }),
        });
      } catch (e) {
        return;
      }
      if ((projectList.dataset.activeProject || "") === name) {
        window.location.href = "/";
        return;
      }
      await refreshSidebar();
    });
    refreshSidebar({ seed: true });
    window.setInterval(() => refreshSidebar({ chime: true }), 2500);
  }
})();
