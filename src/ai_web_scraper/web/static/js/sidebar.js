import { DONE_STATUSES, playDoneChime, readNotifiedJobs, writeNotifiedJobs } from "./notify.js";
import { loadProjectIntoForm } from "./setup.js";
import { $, $$ } from "./util.js";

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

export function initSidebar() {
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
}
