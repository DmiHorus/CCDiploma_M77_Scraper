import { $ } from "./util.js";

export const DONE_STATUSES = new Set(["COMPLETED", "COMPLETED_WITH_WARNINGS"]);
const CHIME_KEY = "scraper-done-chime-v1";

export function readNotifiedJobs() {
  try {
    return new Set(JSON.parse(sessionStorage.getItem(CHIME_KEY) || "[]"));
  } catch (e) {
    return new Set();
  }
}

export function writeNotifiedJobs(ids) {
  try {
    sessionStorage.setItem(CHIME_KEY, JSON.stringify([...ids]));
  } catch (e) {}
}

export function rememberCompletedJob(jobId) {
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

export function playDoneChime() {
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

export function initNotify() {
  const chimeToggle = $("#chime-enabled");
  if (chimeToggle) {
    chimeToggle.checked = chimeEnabled();
    chimeToggle.addEventListener("change", () => {
      try {
        localStorage.setItem(CHIME_ENABLED_KEY, chimeToggle.checked ? "1" : "0");
      } catch (e) {}
    });
  }
}
