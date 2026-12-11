import { playDoneChime, rememberCompletedJob } from "./notify.js";
import { $, $$, pluralizeRu, reportError, showError } from "./util.js";

export function initJob() {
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
        showError(errorEl, text);
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = originalLabel;
        }
        return;
      }
      await refresh();
    });
  }
}
