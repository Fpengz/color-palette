import { html, render } from "lit-html";
import { $ } from "./components/dom.js";
import { responseError } from "./api/client.js";
import { currentLocale, fillTemplate, setLocale, t } from "./i18n/index.js";
import {
  blankReading, decodeText, jobDraft, jobPayload, nextRound, route, sampleDraft, samplePayload,
} from "./features/records/draft.mjs";
import { confirmView, importView, jobForm, jobsView, jobView, sampleView } from "./features/records/views.js";

const API = "/api/records";
const dialog = $("#dialog");
const state = {
  view: "loading", jobs: [], query: "", job: null, sample: null, draft: null, dirty: false, busy: false,
  decidedBy: "", importText: "", importUnit: "", importError: "", importFor: "", confirm: null, error: "",
};
let shownHash = location.hash;
let visit = 0;

async function request(path, method = "GET", body) {
  let response;
  try {
    response = await fetch(API + path, {
      method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error(t("recOffline"));
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(Array.isArray(data.detail) ? t("recInvalid") : responseError(data, t("recOffline")));
  return data;
}

const views = { jobs: jobsView, job: (_, app) => jobView(state.job, app), jobForm, sample: sampleView };

function draw() {
  document.documentElement.lang = currentLocale === "zh" ? "zh-CN" : "en";
  document.title = (state.sample?.code ?? state.job?.code ?? t("recTitle")) + " · Chromix";
  for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
  for (const node of document.querySelectorAll("[data-locale]")) {
    node.setAttribute("aria-pressed", String(node.dataset.locale === currentLocale));
  }
  render(state.view === "loading" ? html`<p class="note">${t("recLoading")}</p>`
    : state.view === "failed" ? html`<p class="error" role="alert">${state.error}</p>
      <button @click=${open}>${t("labRetry")}</button> <a class="button" href="#/">${t("recTitle")}</a>`
    : views[state.view](state, app), $("#view"));
  if (dialog.open) render(state.confirm ? confirmView(state.confirm, app) : importView(state, app), dialog);
}

function notify(message, failed = false) {
  const box = $("#notice");
  box.textContent = message;
  box.dataset.failed = failed;
}

async function open() {
  const task = ++visit;
  const target = route(location.hash);
  Object.assign(state, { sample: null, draft: null, dirty: false, busy: false });
  try {
    const loaded = target.view === "jobs" ? (await request("/jobs")).jobs
      : target.job ? await request("/jobs/" + target.job) : null;
    if (task !== visit) return;
    state.job = target.job ? loaded : null;
    if (target.view === "jobs") state.jobs = loaded;
    if (target.view === "jobForm") state.draft = jobDraft(state.job);
    if (target.view === "sample") {
      state.sample = state.job.samples.find(sample => sample.id === target.sample) ?? null;
      if (target.sample && !state.sample) throw new Error(t("error_record_not_found"));
      const last = state.job.samples.at(-1);
      state.draft = state.sample ? sampleDraft(state.sample) : last ? nextRound(last) : sampleDraft();
    }
    state.view = target.view;
  } catch (error) {
    if (task !== visit) return;
    state.view = "failed";
    state.error = error.message;
  }
  draw();
  window.scrollTo(0, 0);
  $("#view h1")?.focus({ preventScroll: true });
}

// Show one busy state, keep the form on failure and report the reason.
async function working(task) {
  if (state.busy) return;
  state.busy = true;
  notify("");
  draw();
  try {
    await task();
  } catch (error) {
    notify(error.message, true);
  } finally {
    state.busy = false;
    draw();
  }
}

function go(hash) {
  state.dirty = false;
  if (location.hash === hash) return open();
  location.hash = hash;
}

function ask(confirm) {
  state.confirm = confirm;
  render(confirmView(confirm, app), dialog);
  dialog.showModal();
}

const app = {
  draw,
  edited() {
    state.dirty = true;
    notify("");
    draw();
  },
  closeDialog: () => dialog.close(),
  saveJob(event) {
    event.preventDefault();
    return working(async () => {
      const saved = await request(state.job ? "/jobs/" + state.job.id : "/jobs", state.job ? "PUT" : "POST", jobPayload(state.draft));
      go("#/job/" + saved.id);
    });
  },
  saveSample(event) {
    event.preventDefault();
    return working(async () => {
      const payload = samplePayload(state.draft);
      const job = state.sample
        ? await request("/samples/" + state.sample.id, "PUT", payload)
        : await request(`/jobs/${state.job.id}/samples`, "POST", payload);
      const sample = state.sample ? job.samples.find(item => item.id === state.sample.id) : job.samples.at(-1);
      Object.assign(state, { job, sample, draft: sampleDraft(sample), dirty: false });
      shownHash = `#/job/${job.id}/sample/${sample.id}`;
      history.replaceState(null, "", shownHash);
      notify(t("recSaved"));
      window.scrollTo({ top: 0 });
    });
  },
  askFinalize(event) {
    event.preventDefault();
    const decision = event.submitter.value;
    const { sample } = state;
    ask({
      title: t("recFinalize"), danger: false, action: t(decision === "accepted" ? "recAccept" : "recReject"),
      message: fillTemplate(t("recFinalizeConfirm"), { code: sample.code, decision: t("rec_" + decision) }),
      run: () => {
        dialog.close();
        return working(async () => {
          const job = await request(`/samples/${sample.id}/finalize`, "POST", { decision, decided_by: state.decidedBy });
          const final = job.samples.find(item => item.id === sample.id);
          Object.assign(state, { job, sample: final, draft: sampleDraft(final) });
          notify(t("recFinalized"));
          window.scrollTo({ top: 0 });
        });
      },
    });
  },
  askDelete() {
    ask({
      title: t("recDelete"), danger: true, action: t("recDelete"),
      message: fillTemplate(t("recDeleteConfirm"), { code: state.job.code }),
      run: () => {
        dialog.close();
        return working(async () => {
          await request("/jobs/" + state.job.id, "DELETE");
          go("#/");
        });
      },
    });
  },
  importSpectrum(use) {
    Object.assign(state, { confirm: null, importFor: use, importText: "", importUnit: "", importError: "" });
    render(importView(state, app), dialog);
    dialog.showModal();
  },
  async readFile(event) {
    const file = event.target.files[0];
    if (!file) return;
    state.importText = file.size > 500_000 ? "" : decodeText(await file.arrayBuffer());
    state.importError = file.size > 500_000 ? t("recFileLarge") : "";
    draw();
  },
  async readSpectrum(event) {
    event.preventDefault();
    if (state.busy) return;
    state.busy = true;
    state.importError = "";
    draw();
    try {
      const { readings } = await request("/spectra/parse", "POST", { text: state.importText, unit: state.importUnit });
      const added = readings.map(reading => ({ ...blankReading(), ...reading }));
      if (state.importFor === "target") {
        if (added.length > 1) throw new Error(t("recOneTarget"));
        state.draft.target = added[0];
      } else {
        const kept = state.draft.readings.filter(item => item.spectrum || item.lab.some(value => String(value).trim()));
        if (kept.length + added.length > 20) throw new Error(t("recReadingLimit"));
        state.draft.readings = [...kept, ...added];
      }
      state.dirty = true;
      dialog.close();
    } catch (error) {
      state.importError = error.message;
    } finally {
      state.busy = false;
      draw();
    }
  },
};

window.addEventListener("hashchange", () => {
  if (location.hash === shownHash) return;
  if (state.dirty) {
    const next = location.hash;
    history.replaceState(null, "", shownHash || "#/");
    ask({
      title: t("recLeaveTitle"), message: t("recLeaveText"), action: t("recLeave"), danger: true,
      run: () => { dialog.close(); go(next); },
    });
    return;
  }
  shownHash = location.hash;
  notify("");
  open();
});
window.addEventListener("beforeunload", event => { if (state.dirty) event.preventDefault(); });
for (const button of document.querySelectorAll("[data-locale]")) {
  button.addEventListener("click", () => { if (setLocale(button.dataset.locale)) draw(); });
}
draw();
open();
