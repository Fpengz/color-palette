import { createCards } from "./features/workspace/cards.js";
import { renderArtwork } from "./components/artwork.js";
import { preferences, settingsStatus, initializeSettings, displaySettings } from "./features/assistant/settings.js";
import { $ } from "./components/dom.js";
import { t, currentLocale, translations, setLocale, fillTemplate } from "./i18n/index.js";
import { toolPost, responseError } from "./api/client.js";
import { targetWorkflow, updateCalculateState, setTarget } from "./features/extraction/target.js";
import { initializeViewer, currentFile, currentExtraction, showPalette, loadViewer } from "./features/extraction/viewer.js";
import { materials, addMaterial, defaults, mixPayload } from "./features/formulation/materials.js";
import { lastResult, clearResult, renderResult } from "./features/formulation/results.js";
import { renderLabReport } from "./features/comparison/report.js";
import { drawSpectrum, spectrumContext } from "./features/spectrum/plot.js";
import { encode, product, productEvidence, productRequest, renderProducts, version } from "./features/workspace/products.mjs";
import { mayShare, modelWorkspace, recallIntent, references } from "./features/workspace/recall.mjs";
import { renderSources } from "./features/workspace/sources.mjs";
import { historyController } from "./storage/conversations.mjs";
import { renderHistory, mountIcons, renderRecipe, renderContext, setupSearch, updateStep } from "./components/components.mjs";
import { modelSettings } from "./features/assistant/models.mjs";
import { parseRequest, planSteps, swatchIndex } from "./features/assistant/intent.mjs";
import { spectrum } from "./features/spectrum/spectrum.mjs";
import { trialMemory } from "./features/trials/trial-memory.mjs";

const records = new WeakMap();
const { resultCard, renderColors, recipeCard, showCaption, paletteCard, spectrumCard } = createCards(records, pickColor);

function pickColor(hex, colors, source) {
  if (chatRequest) return;
  setTarget(hex, null, source);
  attached.viewer = { palette: colors, target: hex, source };
  renderAttachments();
  appendChat("Chromix", t("picked") + " · " + hex);
  conversations.changed(true);
  question.focus();
}

let conversations;
let historyReady;
let labReport;

function showLabReport({ delta_e_00, delta_lab }) {
  labReport = { delta_e_00, delta_lab };
  renderLabReport(labReport);
}

let mixTask = 0;
initializeViewer(openPanel);

$("#calculate").addEventListener("click", async () => {
  const button = $("#calculate");
  const error = $("#errorMessage");
  error.textContent = "";
  const payload = mixPayload();
  const task = ++mixTask;
  button.disabled = true;
  button.querySelector("span").textContent = t("optimizing");
  try {
    const response = await fetch("/api/mix", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const data = await response.json();
    if (!response.ok) throw new Error(responseError(data, t("unableCalculate")));
    if (task !== mixTask) return;
    renderResult(data);
    $("#useMix").disabled = false;
  } catch (err) {
    if (task === mixTask) error.textContent = err.message || t("unableCalculate");
  } finally {
    if (task === mixTask) {
      button.disabled = false;
      button.querySelector("span").textContent = t("calculateFormula");
    }
  }
});

const labInputs = [...document.querySelectorAll("#labInputs input")];
let labTimer;
let labRequest;

let pausedRun = null;
let awaitingInput = null;
let chatSpectrum = null;
let attached = {};
let chatReadings = null;
let chatRequest;
let chatHistory = [];
const question = $("#chatQuestion");

const models = modelSettings(t);
const trials = trialMemory(t, resetContext, models.headers, () => ({
  conversationId: conversations.activeId,
}), refreshProducts);
initializeSettings(resetContext, () => trials.forget());
let baseline = null;

function renderBaseline() {
  renderAttachments();
  document.querySelectorAll("#useLab, #compare [data-action], #compare [data-i18n=chatWhy]").forEach(button => {
    button.disabled = !chatReadings || !!chatRequest;
  });
  trials.busy(!!chatRequest);
  $("#pinSample").disabled = !chatReadings || !!chatRequest;
  $("#pinSample").textContent = t(baseline ? "unpinSample" : "pinSample");
  $("#pinStatus").textContent = baseline
    ? fillTemplate(t("pinnedSample"), { lab: baseline.join(", ") }) : t("pinHelp");
  $('[data-action="compare_previous"]').disabled = !baseline || !chatReadings || !!chatRequest;
}

$("#pinSample").onclick = () => {
  baseline = baseline ? null : chatReadings.measured;
  resetContext();
};

function showTools(tools = {}) {
  const log = $("#chatLog");
  for (const [name, result] of Object.entries(tools)) {
    const panel = document.createElement("div");
    panel.className = "agent-result";
    if (name === "compare_previous") {
      panel.textContent = result.status ? t("missingPin") : fillTemplate(t("comparedPin"), {
        before: result.before.toFixed(3), after: result.after.toFixed(3),
      });
    } else if (name === "plan_trial") {
      panel.textContent = t("trialTool");
      for (const step of result.steps) {
        const label = document.createElement("label");
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        label.append(checkbox, t(step));
        panel.append(label);
      }
    }
    records.set(panel, { kind: "tool", name, result });
    log.append(panel);
  }
}

function refreshProducts() {
  for (const node of document.querySelectorAll("#chatLog .products")) {
    renderProducts(node, records.get(node), snapshotLog(), conversations, trials.confirmed(), jumpToSource, t);
  }
}

function resetContext() {
  refreshProducts();
  for (const node of document.querySelectorAll("#chatLog .recall")) {
    renderSources(node, records.get(node).refs, conversations, trials, jumpToSource, t);
  }
  chatHistory = [];
  trials.reset();
  renderBaseline();
  conversations?.changed(true);
}

function resetChat() {
  pausedRun = null;
  awaitingInput = null;
  chatRequest?.abort();
  chatRequest = null;
  renderBaseline();
  chatHistory = [];
  trials.reset();
  question.value = "";
  $("#chatLog").replaceChildren();
  $("#chatControls").disabled = false;
  $("#chatStatus").textContent = "";
}

function appendChat(speaker, text) {
  const entry = document.createElement("p");
  const label = document.createElement("strong");
  entry.classList.toggle("operator", speaker === t("chatUser"));
  label.textContent = speaker;
  entry.append(label, text);
  records.set(entry, { kind: "message", operator: speaker === t("chatUser"), text });
  const log = $("#chatLog");
  log.append(entry);
  log.scrollTop = log.scrollHeight;
  return entry;
}

$("#chatReset").onclick = () => switchConversation(null);
document.querySelectorAll("#compare [data-action], #compare [data-i18n=chatWhy]").forEach(button => {
  button.onclick = () => {
    $("#compare").close();
    question.value = button.textContent;
    submitQuestion(button.dataset.action);
  };
});

$("#labChat").onsubmit = async event => {
  event.preventDefault();
  await submitQuestion();
};

async function jumpToSource(id, { position, trialId }) {
  if (!conversations.entry(id)) return;
  await switchConversation(id);
  if (conversations.activeId !== id) return;
  let result = $("#chatLog").children[position];
  if (position < 0) {
    if (!trialId) return openPanel("compare");
    openPanel("memory");
    result = [...$("#trialLibrary").children].find(item => item.dataset.trialId === trialId);
    $("#trialLibrary").closest("details").open = true;
  }
  if (!result) return;
  result.tabIndex = -1;
  result.focus({ preventScroll: true });
  result.scrollIntoView({ block: "center" });
}

function sourceCard(refs) {
  const node = document.createElement("section");
  records.set(node, { kind: "sources", refs });
  $("#chatLog").append(node);
  renderSources(node, refs, conversations, trials, jumpToSource, t);
}

async function recall(text, context, signal) {
  const confirmed = trials.confirmed();
  const last = records.get($("#chatLog").lastElementChild?.previousElementSibling);
  if (context.followUp && last?.kind === "products" && last.matches.length) {
    const matches = [];
    for (const { id, position, score } of last.matches) {
      const data = await conversations.load(id);
      signal.throwIfAborted();
      const entry = conversations.entry(id);
      const item = data && product(data.log, position, confirmed, id);
      if (entry && item) matches.push({ id, title: entry.title, items: productEvidence(item, score) });
    }
    if (matches.length) return matches;
  }
  const matches = await conversations.search(text, { ...context, signal }, confirmed);
  // Resolve a pronoun or swatch number only against the immediately preceding source.
  if (!matches.length && context.followUp) {
    if (last?.kind === "sources") {
      const hit = await conversations.resolve(last.refs[0], confirmed);
      signal.throwIfAborted();
      if (hit) return [hit];
    }
  }
  signal.throwIfAborted();
  if (matches.length) sourceCard(references(matches));
  return matches;
}

async function submitQuestion(action, file) {
  const text = question.value.trim();
  if ((!text && !file) || chatRequest) return;
  if (text && !file) conversations.changed(true);
  const pending = appendChat(t("chatUser"), [text, file?.name].filter(Boolean).join("\n"));
  question.value = "";
  const controller = new AbortController();
  chatRequest = controller;
  renderBaseline();
  $("#chatControls").disabled = true;
  const stop = document.createElement("button");
  stop.type = "button";
  stop.textContent = t("agentStop");
  stop.onclick = () => {
    controller.abort();
    if (!controller.runningSteps && !controller.hasSources) pending.remove();
    question.value = text;
    chatRequest = null;
    $("#chatControls").disabled = false;
    $("#chatStatus").textContent = "";
    renderBaseline();
    conversations.changed(true);
  };
  $("#chatStatus").replaceChildren(t("chatWait"), " ", stop);
  try {
    const request = parseRequest(text);
    if (chatReadings && !productRequest(text) && /compare.*(?:previous|baseline|pinned)|improv|对比.*(?:上次|对照)|改善/i.test(text)) {
      if (request.plan) request.previous = true;
      else action = "compare_previous";
    }
    request.index = swatchIndex(text);
    const resume = pausedRun && !action && (file || request.hex.length || request.numbers.length);
    if (resume) pausedRun.status("stepResumed");
    let tasks = planSteps(text, request, file?.name);
    const visual = !action && !resume && productRequest(text) && !request.csv;
    if (visual && !file && preferences.recall === false) {
      appendChat("Chromix", t("visionDisabled"));
      $("#chatStatus").textContent = "";
      return;
    }
    if (visual) {
      if (preferences.recall === false) appendChat("Chromix", t("visionDisabled"));
      request.visual = true;
      const needImage = file || !snapshotLog().some(row => row.file);
      tasks = needImage ? ["viewer"] : [];
      if (request.kg !== undefined && tasks.length) tasks.push("formula");
      if (!needImage) {
        await searchProducts(controller.signal, true);
        $("#chatStatus").textContent = "";
        return;
      }
    }
    let matches = [];
    if (!visual && !action && !resume && !file && !request.csv && preferences.recall !== false &&
        request.skill !== "memory") {
      const intent = recallIntent(text);
      const current = (attached.viewer && request.skill === "viewer") ||
        (attached.formula && request.skill === "formula") || (chatSpectrum && request.skill === "emission");
      const direct = !request.plan && (intent.historical ||
        (intent.lookup && !current && (!request.hex.length || !intent.reuse)));
      const followUp = !direct && !request.hex.length && (request.index >= 0 ||
        /\b(?:it|that|those|these|this|them|its|their|which one|both|difference|differ)\b|这个|那个|其中|它|哪个|区别|差异/i.test(text));
      const lab = !request.hex.length && request.numbers.length === 6
        ? request.numbers.slice(0, 3) : !direct && !request.hex.length && !tasks.length
          ? chatReadings?.target : undefined;
      matches = await recall(text, { lab, direct, followUp }, controller.signal);
      controller.hasSources = !!matches.length;
      const reuse = tasks.includes("formula") && (direct && intent.reuse ||
        followUp && matches.length && !attached.viewer);
      if (direct && intent.analyze && matches.length && !reuse && !lab) {
        tasks = [];
      } else if ((direct || reuse) && !lab && !(request.hex.length && intent.reuse)) {
        const palette = matches[0]?.items.find(row => row.type === "viewer");
        const formula = matches[0]?.items.find(row => row.type === "formula");
        const source = request.index >= 0 || intent.wants.includes("viewer") ? palette : formula || palette;
        if (reuse && source && !request.hex.length) {
          const chosen = source.colors[Math.max(0, request.index)];
          if (!chosen) {
            $("#chatStatus").textContent = "";
            return requestData("formula", "chooseIndex");
          }
          request.hex = [chosen];
          tasks = tasks.filter(step => step !== "viewer");
        } else {
          if (!matches.length) {
            const entry = appendChat("Chromix", t("noSource"));
            records.get(entry).skipRecall = true;
          }
          $("#chatStatus").textContent = "";
          return;
        }
      }
    }
    let offset = 0;
    if (resume) {
      const saved = pausedRun.request;
      request.visual = saved.visual;
      request.kg ??= saved.kg;
      if (request.index < 0) request.index = saved.index;
      if (!request.hex.length && !request.invalidHex) request.hex = saved.hex;
      tasks = [...pausedRun.remaining];
      offset = pausedRun.offset;
      if (file && tasks[0] === "formula" && !/\.(csv|txt)$/i.test(file.name)) tasks.unshift("viewer");
    }
    pausedRun = null;
    awaitingInput = null;
    const run = sequence => {
      controller.runningSteps = true;
      return runInline(sequence, request, file, controller.signal, offset);
    };
    if (!action && tasks.length) {
      await run(tasks);
      return;
    }
    const headers = models.headers();
    const provider = headers["X-Chromix-Provider"];
    const share = preferences.cloudRecall === true;
    const allowed = mayShare(provider, share);
    const caption = allowed && attached.viewer && snapshotLog().findLast(row => row.file)?.vision?.caption;
    const context = caption ? { ...attached, imageDescription: caption } : attached;
    const workspace = modelWorkspace(context, matches, provider, share);
    const history = chatHistory.filter(turn => !turn.recalled || allowed)
      .map(({ question, answer }) => ({ question, answer }));
    const response = await fetch(chatReadings ? "/api/lab/chat" : "/api/agent/chat", {
      method: "POST",
      headers,
      signal: controller.signal,
      body: JSON.stringify({
        action, previous: baseline, workspace,
        ...chatReadings, question: text, locale: currentLocale, history,
        system_prompt: preferences.system_prompt || (chatReadings ? t("promptDefault") : ""),
        memory: preferences.memory, experience: allowed ? trials.context() : "",
      }),
    });
    const data = await response.json();
    if (controller.signal.aborted) return;
    if (!response.ok) {
      const errorKey = "error_" + data.detail?.code;
      if (!controller.hasSources) pending.remove();
      question.value = text;
      $("#chatStatus").textContent = translations[currentLocale][errorKey] || t("chatFail");
      return;
    }
    const { answer, tools, skill, steps } = data;
    if (!action) trials.observe(text);
    if (skill || steps) {
      await run(planSteps(text, request, null, steps || [skill]));
      return;
    }
    const reply = appendChat("Chromix", answer);
    if (matches.length) records.get(reply).skipRecall = true;
    showTools(tools);
    $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
    const recalled = allowed && (!!caption || !!matches.length || !!trials.context() || chatHistory.some(turn => turn.recalled));
    chatHistory = preferences.depth
      ? [...chatHistory, { question: text, answer, recalled }].slice(-preferences.depth) : [];
    question.value = "";
    $("#chatStatus").textContent = "";
  } catch {
    if (controller.signal.aborted) return;
    if (!controller.hasSources) pending.remove();
    question.value = text;
    $("#chatStatus").textContent = t("chatFail");
  } finally {
    if (chatRequest === controller) {
      await conversations.changed(true);
      if (chatRequest !== controller) return;
      chatRequest = null;
      renderBaseline();
      $("#chatControls").disabled = false;
      if (!$("dialog[open]") && !narrow.matches) question.focus({ preventScroll: true });
      const log = $("#chatLog");
      if (log.lastElementChild?.classList.contains("products")) {
        log.lastElementChild.scrollIntoView({ block: "start" });
      } else log.scrollTop = log.scrollHeight;
    }
  }
}

function updateLab() {
  chatReadings = null;
  labReport = null;
  trials.setSample(null);
  if (chatRequest) stopConversation();
  chatHistory = [];
  trials.reset();
  renderBaseline();
  clearTimeout(labTimer);
  labRequest?.abort();
  $("#labScore").textContent = "—";
  $("#labAdvice").replaceChildren();
  const message = $("#labMessage");
  const invalid = labInputs.some(input => !input.validity.valid && !input.validity.valueMissing
    || input.validity.badInput);
  if (invalid || labInputs.some(input => !input.value)) {
    message.textContent = t(invalid ? "labInvalid" : "labEmpty");
    return;
  }
  message.textContent = "…";
  const values = labInputs.map(input => input.valueAsNumber);
  labTimer = setTimeout(async () => {
    labRequest = new AbortController();
    const { signal } = labRequest;
    try {
      const response = await fetch("/api/lab/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target: values.slice(0, 3), measured: values.slice(3) }),
        signal,
      });
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (signal.aborted) return;
      showLabReport(result);
      chatReadings = { target: values.slice(0, 3), measured: values.slice(3) };
      trials.setSample({
        ...chatReadings, score: result.delta_e_00,
        imagePosition: snapshotLog().findLastIndex(row => row.file),
      });
      conversations?.changed(true);
      renderBaseline();
      $("#chatControls").disabled = false;
      $("#chatStatus").textContent = "";
    } catch {
      if (signal.aborted) return;
      const retry = document.createElement("button");
      retry.textContent = t("labRetry");
      retry.onclick = updateLab;
      message.replaceChildren(t("labError"), " ", retry);
    }
  }, 150);
}

$("#labInputs").addEventListener("input", event => {
  if (labInputs.slice(0, 3).includes(event.target)) {
    baseline = null;
    trials.resetTarget();
  }
  updateLab();
});
$("#labExample").onclick = () => {
  baseline = null;
  trials.resetTarget();
  labInputs.forEach((input, i) => { input.value = [60, 0, 2, 57.2, 0.8, 4.1][i]; });
  updateLab();
};
$("#labClear").onclick = () => {
  baseline = null;
  trials.resetTarget();
  labInputs.forEach(input => { input.value = ""; });
  updateLab();
  labInputs[0].focus();
};

function applyTranslations() {
  displaySettings();
  if (labReport) {
    $("#labAdvice").replaceChildren();
    showLabReport(labReport);
  } else if (!conversations) updateLab();
  conversations?.refresh();
  document.documentElement.lang = currentLocale === "zh" ? "zh-CN" : "en";
  document.title = t("pageTitle");
  $("#pageDescription").content = t("pageDescription");
  document.querySelectorAll("[data-i18n]").forEach(element => {
    const value = t(element.dataset.i18n);
    const attribute = element.dataset.i18nAttribute;
    if (attribute) {
      element.setAttribute(attribute, value);
    } else if (element.dataset.i18nHtml === "true") {
      element.innerHTML = value;
    } else {
      element.textContent = value;
    }
  });
  document.querySelectorAll(".language-button").forEach(button => {
    const active = button.dataset.locale === currentLocale;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  document.querySelectorAll(".material-row").forEach(row => {
    if (row.dataset.nameKey) row.querySelector(".mat-name").value = t(row.dataset.nameKey);
    row.querySelectorAll("[data-label-key]").forEach(input => {
      input.setAttribute("aria-label", t(input.dataset.labelKey));
    });
  });
  const state = targetWorkflow.snapshot();
  if (state.targetSelected) {
    setTarget($("#targetHex").value, state.selectedTargetPayload, state.selectedTargetSource);
  } else if (currentFile) {
    $("#targetSource").textContent = t("noImageTarget");
  }
  if (currentExtraction) showPalette(state.displayedPaletteSource);
  if (lastResult) renderResult(lastResult, false);
}

function initializeLanguageControls() {
  document.querySelectorAll(".language-button").forEach(button => {
    button.addEventListener("click", event => {
      event.preventDefault();
      if (setLocale(button.dataset.locale)) applyTranslations();
    });
  });
  applyTranslations();
}

setTarget("#D8503F");
targetWorkflow.resetForNewImage();
updateCalculateState();
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initializeLanguageControls, { once: true });
} else {
  initializeLanguageControls();
}

function hideMobile() {
  if (narrow.matches) {
    document.body.classList.remove("toggle");
    $("main").inert = false;
  }
}

function openPanel(id) {
  hideMobile();
  const dialog = document.getElementById(id);
  if (dialog.open) return;
  $("dialog[open]")?.close();
  if (id === "models") models.open();
  if (id === "settings" || id === "memory") {
    settingsStatus.textContent = "";
    dialog.firstElementChild.nextElementSibling.append(settingsStatus);
  }
  if (id === "formula") {
    $("#mixTarget").textContent = targetWorkflow.snapshot().targetSelected
      ? t("targetColor") + " · " + $("#targetHex").value : t("selectFirst");
  }
  dialog.showModal();
}

document.querySelectorAll("[data-open]").forEach(button => {
  button.onclick = () => {
    if (button.closest(".starters") && !question.value.trim()) {
      question.value = button.querySelector("b").textContent;
      submitQuestion();
    } else openPanel(button.dataset.open);
  };
});
document.querySelectorAll("[data-close]").forEach(button => {
  button.onclick = () => button.closest("dialog").close();
});
const narrow = matchMedia("(max-width: 760px)");
function toggleRail() {
  const toggled = document.body.classList.toggle("toggle");
  $("main").inert = narrow.matches && toggled;
  ($("#expand").offsetWidth ? $("#expand") : $("#collapse")).focus();
}
$("#scrim").onclick = $("#collapse").onclick = $("#expand").onclick = toggleRail;
narrow.addEventListener("change", () => {
  document.body.classList.remove("toggle");
  $("main").inert = false;
});
if (!/Mac|iPhone|iPad/.test(navigator.platform)) {
  $("#skillKey").textContent = "Ctrl K";
  $("#newKey").textContent = "⇧ Ctrl O";
}
document.addEventListener("keydown", async event => {
  if (event.isComposing || event.keyCode === 229 || $("dialog[open]")) return;
  if (event.key === "Escape" && narrow.matches && document.body.classList.contains("toggle")) toggleRail();
  if (event.ctrlKey || event.metaKey) {
    if (event.key.toLowerCase() === "k") {
      event.preventDefault();
      await historyReady;
      openPanel("skills");
    } else if (event.shiftKey && event.key.toLowerCase() === "o") {
      event.preventDefault();
      await historyReady;
      $("#chatReset").click();
    }
  }
});
const chatFile = document.createElement("input");
chatFile.type = "file";
chatFile.accept = "image/png,image/jpeg,image/webp,.csv,.txt";
chatFile.onchange = () => {
  const file = chatFile.files[0];
  chatFile.value = "";
  if (file) submitQuestion(null, file);
};
$("#attach").onclick = () => chatFile.click();
question.onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    $("#labChat").requestSubmit();
  }
};
question.addEventListener("paste", event => {
  const file = event.clipboardData?.files[0];
  if (file?.type.startsWith("image/")) {
    event.preventDefault();
    submitQuestion(null, file);
  }
});
$("#labChat").ondragover = event => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  $("#labChat").dataset.drop = t("dropFile");
};
$("#labChat").ondragleave = () => delete $("#labChat").dataset.drop;
$("#labChat").ondrop = event => {
  delete $("#labChat").dataset.drop;
  event.preventDefault();
  if (event.dataTransfer.files.length) submitQuestion(null, event.dataTransfer.files[0]);
};

function renderAttachments() {
  const ids = Object.keys(attached).concat(chatReadings ? ["compare"] : []);
  const items = ids.map(id => ({
    id, title: t(id) + (id === "compare" ? " ΔE00 " + $("#labScore").textContent : ""),
    label: t("removeContext") + " " + t(id),
  }));
  renderContext($("#attachments"), items, id => {
    delete attached[id];
    if (id === "compare") $("#labClear").click();
    if (id === "emission") chatSpectrum = null;
    chatHistory = [];
    renderAttachments();
    conversations.changed(true);
  });
}

function attach(key, value) {
  if (key !== "compare") attached[key] = value;
  if (key === "viewer") paletteCard(currentFile, value.palette, value.source);
  if (key === "emission") spectrumCard(chatSpectrum);
  if (key === "formula") recipeCard(lastResult);
  conversations.changed(true);
  renderAttachments();
  document.getElementById(key).close();
  question.focus();
}

$("#useLab").onclick = () => attach("compare");
$("#useImage").onclick = () => {
  const { displayedPaletteSource, targetSelected } = targetWorkflow.snapshot();
  const source = displayedPaletteSource === "roi" ? currentExtraction : currentExtraction.full_frame;
  attach("viewer", {
    source: displayedPaletteSource,
    palette: source.palette.map(({ hex, share }) => [hex, share + "%"]),
    target: targetSelected ? $("#targetHex").value : undefined,
  });
};
$("#formula").oninput = () => { $("#useMix").disabled = true; };
$("#useMix").onclick = () => attach("formula", {
  target: lastResult.target.hex, predicted: lastResult.predicted.hex,
  delta: lastResult.delta_e, metric: lastResult.delta_e_metric,
  estimate_kg: lastResult.recipe.filter(row => row.mass_kg).map(row => [row.name, row.mass_kg]),
});
$("#samples").oninput = () => {
  const result = spectrum($("#samples").value);
  const panel = $("#spectrum");
  $("#useLight").disabled = !result;
  panel.textContent = result ? "" : t("badCsv");
  if (!result) return;
  drawSpectrum(panel, result);
};

$("#sampleLight").onclick = () => {
  $("#samples").value = Array.from({ length: 81 }, (_, i) => {
    const nm = 380 + i * 5;
    const y = Math.exp(-(((nm - 450) / 16) ** 2)) + 0.65 * Math.exp(-(((nm - 565) / 75) ** 2));
    return nm + ", " + y.toFixed(4);
  }).join("\n");
  $("#samples").oninput();
};
$("#csv").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  $("#samples").value = file.size <= 64000 ? await file.text().catch(() => "") : "";
  $("#samples").oninput();
  event.target.value = "";
};
$("#useLight").onclick = () => {
  chatSpectrum = $("#samples").value;
  const { points, peak, wavelength } = spectrum($("#samples").value);
  attach("emission", spectrumContext({ points, peak, wavelength }));
};

mountIcons();
setupSearch($("#skills"), t);

renderArtwork();

function requestData(skill, key, file = false) {
  awaitingInput = skill;
  const entry = appendChat("Chromix", t(key));
  if (file) addUpload(entry);
}

function addUpload(entry) {
  records.get(entry).upload = true;
  const upload = document.createElement("button");
  upload.textContent = t("uploadData");
  upload.onclick = () => chatFile.click();
  entry.append(upload);
}

async function inlineCompare({ hex, numbers }, signal) {
  const digital = hex.length === 2;
  if (!digital && (hex.length || (numbers.length !== 6 && (numbers.length || !chatReadings)))) {
    return requestData("compare", "askLab");
  }
  const readings = numbers.length === 6
    ? { target: numbers.slice(0, 3), measured: numbers.slice(3) } : chatReadings;
  const result = digital
    ? await toolPost("/api/lab/from-hex", hex, signal, "labInvalid")
    : await toolPost("/api/lab/compare", readings, signal, "labInvalid");
  const { target, measured } = digital ? result : readings;
  if (target.some((value, i) => value !== chatReadings?.target[i])) {
    baseline = null;
    trials.resetTarget();
  }
  clearTimeout(labTimer);
  labRequest?.abort();
  chatReadings = { target, measured };
  const values = [...target, ...measured];
  labInputs.forEach((input, i) => { input.value = values[i]; });
  $("#labAdvice").replaceChildren();
  showLabReport(result);
  if (digital || numbers.length) {
    trials.setSample({
      target, measured, score: result.delta_e_00, digital,
      imagePosition: snapshotLog().findLastIndex(row => row.file),
    });
    trials.reset();
    chatHistory = [];
  }
  const format = values => values.map(n => +n.toFixed(3)).join(", ");
  const card = resultCard("compare", "ΔE00 " + $("#labScore").textContent + "\n" +
    t("labTarget") + " · " + format(target) + "\n" + t("labMeasured") + " · " + format(measured));
  records.get(card).readings = chatReadings;
  if (digital) {
    card.append("\n", t("digitalLab"));
    renderColors(card, [[hex[0], t("target")], [hex[1], t("labMeasured")]]);
  }
  for (const row of $("#labAdvice").children) card.append("\n", row.firstChild.textContent, " · ", row.lastChild.textContent);
}

async function inlineMix({ hex, kg, invalidMass, invalidHex, index }, signal, fromPalette) {
  if (invalidMass || kg !== undefined && !(kg > 0)) return requestData("formula", "invalidMass");
  if (invalidHex) return requestData("formula", "askMix");
  const viewer = attached.viewer;
  const picked = viewer?.palette[index]?.[0];
  if (!hex.length && index >= 0 && !picked) return requestData("formula", "chooseIndex");
  const first = viewer?.palette[0]?.[0];
  const target = hex[0] || picked || viewer?.target || (fromPalette ? first : attached.formula?.target || first);
  if (!target) return requestData("formula", "askMix", true);
  const payload = mixPayload();
  payload.target = target;
  payload.target_source = !hex.length && attached.viewer?.palette.some(([color]) => color === target)
    ? attached.viewer.source || "full_frame" : "manual";
  payload.batch_kg = kg ?? payload.batch_kg;
  if (!(payload.batch_kg > 0)) return requestData("formula", "invalidMass");
  const result = await toolPost("/api/mix", payload, signal, "unableCalculate");
  $("#batchMass").value = payload.batch_kg;
  setTarget(target, null, payload.target_source);
  if (viewer && picked && !hex.length) viewer.target = picked;
  else if (hex.length && viewer) delete viewer.target;
  const rows = result.recipe.filter(row => row.mass_kg > 0);
  attached.formula = {
    target, predicted: result.predicted.hex, comparison_lab: result.comparison_lab, delta: result.delta_e, metric: result.delta_e_metric,
    estimate_kg: rows.map(row => [row.name, row.mass_kg]),
  };
  recipeCard(result, fromPalette && !hex.length && !viewer.target && !picked);
}

function productCard(record, log) {
  const node = document.createElement("section");
  records.set(node, record);
  $("#chatLog").append(node);
  return renderProducts(node, record, log, conversations, trials.confirmed(), jumpToSource, t);
}

async function searchProducts(signal, explicit) {
  const log = snapshotLog();
  const position = log.findLastIndex(row => row.file);
  if (position < 0) return;
  const card = $("#chatLog").children[position];
  const row = records.get(card);
  const status = $("#chatStatus").firstChild;
  if (status) status.textContent = t("visionSearch") + " ";
  try {
    if (row.vision?.version !== version) {
      const embedding = await encode(row.file, signal);
      signal.throwIfAborted();
      row.vision = embedding;
      log[position].vision = embedding;
      const model = preferences.captionModel ?? "qwen3-vl:4b";
      // A slow optional language model must not block retrieval or the next turn.
      if (model) encode(row.file, signal, model, currentLocale).then(({ caption }) => {
        if (!card.isConnected || !caption || signal.aborted) return;
        embedding.caption = caption;
        showCaption(card, caption);
        refreshProducts();
        conversations.changed(true);
      }).catch(() => {});
      conversations.changed(true);
    }
    const result = await conversations.similar(row.vision, encode, signal);
    signal.throwIfAborted();
    if (result.matches.length || explicit || result.skipped) {
      await productCard({ kind: "products", id: conversations.activeId, position, ...result }, log);
    }
  } catch {
    signal.throwIfAborted();
    appendChat("Chromix", t("visionUnavailable"));
    await recall(row.file.name, { colors: row.colors.map(([hex]) => hex) }, signal);
  }
}

async function inlineViewer(file, signal) {
  if (file) {
    const form = new FormData();
    form.append("file", file);
    form.append("colors", "5");
    const extraction = await toolPost("/api/extract", form, signal, "couldNotAnalyze");
    const { palette } = extraction;
    loadViewer({ file, extraction, source: "full_frame" });
    delete attached.formula;
    attached.viewer = {
      source: "full_frame",
      palette: palette.map(({ hex, share }) => [hex, share + "%"]),
    };
  }
  if (!attached.viewer) return requestData("viewer", "askPhoto", true);
  paletteCard(file, attached.viewer.palette, attached.viewer.source);
}

async function inlineSpectrum(file, request, signal) {
  if (file && file.size > 64000) return requestData("emission", "badCsv", true);
  const raw = file ? await file.text() : request.csv || (attached.emission && chatSpectrum);
  signal.throwIfAborted();
  if (!raw) return requestData("emission", "csvHelp", true);
  const result = spectrum(raw);
  if (!result) return requestData("emission", "badCsv", true);
  chatSpectrum = raw;
  attached.emission = spectrumContext(result);
  spectrumCard(raw);
}

async function comparePrediction(request, signal) {
  const { target, predicted, comparison_lab: lab } = attached.formula;
  // Never replace measured samples, trial history or a pinned baseline with a simulation.
  const bound = values => [Math.min(100, Math.max(0, values[0])), ...values.slice(1)];
  const readings = { target: bound(lab.target), measured: bound(lab.predicted) };
  const result = await toolPost("/api/lab/compare", readings, signal, "labInvalid");
  request.simulation = readings;
  const format = values => values.map(n => +n.toFixed(3)).join(", ");
  const card = resultCard("compare", "ΔE00 " + result.delta_e_00.toFixed(2) + " · " + t("digitalLab") +
    "\n" + t("target") + " · " + format(lab.target) +
    "\n" + t("predicted") + " · " + format(lab.predicted));
  renderColors(card, [[target, t("target")], [predicted, t("predicted")]]);
  card.append("ΔL*, Δa*, Δb* · ", format(result.delta_lab));
}

async function performStep(step, request, file, signal, completed) {
  const csv = /\.(csv|txt)$/i.test(file?.name);
  switch (step) {
    case "viewer":
      return inlineViewer(csv ? null : file, signal);
    case "emission":
      return inlineSpectrum(csv ? file : null, request, signal);
    case "formula":
      return inlineMix(request, signal, completed.includes("viewer"));
    case "compare": {
      let hex = request.hex;
      if (hex.length < 2 && completed.includes("formula")) {
        return comparePrediction(request, signal);
      } else if (hex.length < 2 && completed.includes("viewer")) {
        const colors = attached.viewer.palette;
        hex = [colors[0][0], hex[0] || colors[1]?.[0]].filter(Boolean);
        if (hex.length < 2) return requestData("compare", "askLab");
      }
      return inlineCompare({ ...request, hex }, signal);
    }
    case "progressStep":
    case "trialStep": {
      const progress = step === "progressStep";
      const reply = await toolPost("/api/lab/chat", {
        ...(request.simulation || chatReadings), previous: request.simulation ? null : baseline, locale: currentLocale,
        action: progress ? "compare_previous" : "plan_trial",
        question: t(progress ? "comparePin" : "chatHow"),
      }, signal, "runFailed");
      if (!progress) appendChat("Chromix", reply.answer);
      showTools(reply.tools);
      return;
    }
    case "memory": {
      const notes = [...$("#trialLibrary article")].map(row => row.firstChild.textContent);
      resultCard("memory", [preferences.memory, ...notes].filter(Boolean).join("\n") || t("noNotes"));
      return;
    }
    default:
      throw new Error(t("runFailed"));
  }
}

function stepHeading(step, number, total) {
  const row = document.createElement("div");
  row.className = "run-step";
  const title = t("stepLabel") + " " + number + " / " + total + " · " + t(step);
  $("#chatLog").append(row);
  return key => {
    records.set(row, { kind: "step", step, number, total, state: key });
    updateStep(row, title, key, t(key));
    $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
  };
}

async function runInline(steps, request, file, signal, offset) {
  let status;
  try {
    for (const [index, step] of steps.entries()) {
      signal.throwIfAborted();
      status = stepHeading(step, offset + index + 1, offset + steps.length);
      status("stepRunning");
      signal.onabort = () => status("stepStopped");
      await performStep(step, request, file, signal, steps.slice(0, index));
      signal.throwIfAborted();
      if (awaitingInput) {
        pausedRun = { request, status, remaining: steps.slice(index), offset: offset + index };
        status("stepWaiting");
        break;
      }
      renderAttachments();
      signal.onabort = null;
      status("stepDone");
      conversations.changed(true);
    }
    if (file && steps.includes("viewer") && preferences.recall !== false && !awaitingInput) {
      await searchProducts(signal, !!request.visual);
    } else if (steps.includes("formula") || steps.includes("compare")) {
      refreshProducts();
    }
  } catch (error) {
    if (!signal.aborted) status?.("stepFailed");
    if (!signal.aborted) appendChat("Chromix", error instanceof TypeError ? t("runFailed") : error.message);
  } finally {
    if (!signal.aborted) {
      question.value = "";
      $("#chatStatus").textContent = "";
      $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
    }
  }
}

// Store typed render data, never markup, handlers, object URLs or model credentials.
function snapshotLog() {
  return [...$("#chatLog").children].map(node => {
    const record = records.get(node);
    if (record.kind === "tool") {
      return { ...record, checked: [...node.querySelectorAll("input")].map(input => input.checked) };
    }
    if (record.kind === "card") {
      const parts = [...node.childNodes].filter(child => child.nodeType === Node.TEXT_NODE);
      return { ...record, text: parts.map(part => part.textContent).join("") };
    }
    return record;
  });
}

function snapshotConversation() {
  const state = targetWorkflow.snapshot();
  return {
    log: snapshotLog(), draft: question.value, history: chatHistory,
    attached, spectrum: chatSpectrum, readings: chatReadings, labReport, baseline,
    lab: labInputs.map(input => input.value), trial: trials.snapshot(),
    paused: pausedRun && {
      remaining: pausedRun.remaining, request: pausedRun.request, offset: pausedRun.offset,
    },
    materials: [...materials.children].map(row => ({
      key: row.dataset.nameKey,
      values: [...row.querySelectorAll("input")].map(input => input.value),
    })),
    batch: $("#batchMass").value,
    target: state.targetSelected && { hex: $("#targetHex").value, source: state.selectedTargetSource },
    viewer: currentExtraction && {
      file: currentFile, extraction: currentExtraction, source: state.displayedPaletteSource,
    },
  };
}

function restoreLog(log) {
  let waiting;
  for (const row of log) {
    switch (row.kind) {
      case "products":
        productCard(row, log);
        break;
      case "sources":
        sourceCard(row.refs);
        break;
      case "message": {
        const entry = appendChat(row.operator ? t("chatUser") : "Chromix", row.text);
        if (row.skipRecall) records.get(entry).skipRecall = true;
        if (row.upload) addUpload(entry);
        break;
      }
      case "step": {
        const update = stepHeading(row.step, row.number, row.total);
        update(row.state === "stepRunning" ? "stepStopped" : row.state);
        if (row.state === "stepWaiting") waiting = update;
        break;
      }
      case "tool": {
        showTools({ [row.name]: row.result });
        $("#chatLog").lastElementChild.querySelectorAll("input").forEach((input, i) => {
          input.checked = row.checked[i];
        });
        break;
      }
      case "card": {
        if (row.file) paletteCard(row.file, row.colors, row.source, row.vision);
        else if (row.spectrum) spectrumCard(row.spectrum);
        else {
          const card = resultCard(row.key, row.text);
          if (row.readings) records.get(card).readings = row.readings;
          if (row.colors) renderColors(card, row.colors, row.selectable, row.source);
          if (row.recipe) {
            records.get(card).recipe = row.recipe;
            renderRecipe(card, row.recipe.rows, row.recipe.summary, t);
          }
        }
        break;
      }
    }
  }
  return waiting;
}

function restoreWorkspace(data) {
  // Invalidate responses from editors closed while a request was pending.
  mixTask++;
  clearTimeout(labTimer);
  labRequest?.abort();
  materials.replaceChildren();
  if (data?.materials) {
    for (const item of data.materials) {
      addMaterial();
      const row = materials.lastElementChild;
      row.dataset.nameKey = item.key;
      row.querySelectorAll("input").forEach((input, index) => {
        input.value = index === 0 && item.key ? t(item.key) : item.values[index];
      });
    }
  } else defaults.forEach(addMaterial);
  $("#batchMass").value = data?.batch ?? $("#batchMass").defaultValue;
  $("#errorMessage").textContent = $("#imageError").textContent = "";
  $("#calculate span").textContent = t("calculateFormula");
  clearResult();
  $("#useMix").disabled = true;
  $("#resultCard").hidden = true;
  loadViewer(data?.viewer, data?.target);
  $("#samples").value = chatSpectrum || "";
  $("#csv").value = "";
  $("#spectrum").replaceChildren();
  $("#useLight").disabled = true;
  if (chatSpectrum) $("#samples").oninput();
  labInputs.forEach((input, i) => { input.value = data?.lab[i] || ""; });
  $("#labAdvice").replaceChildren();
  $("#labScore").textContent = "—";
  $("#labMessage").textContent = t("labEmpty");
  if (labReport) showLabReport(labReport);
}

function restoreConversation(data, drafts = []) {
  resetChat();
  $("#trialDrafts").replaceChildren(...drafts);
  attached = data?.attached || {};
  chatSpectrum = data?.spectrum || null;
  chatReadings = data?.readings || null;
  baseline = data?.baseline || null;
  labReport = data?.labReport || null;
  chatHistory = preferences.depth && data ? data.history.slice(-preferences.depth) : [];
  question.value = data?.draft || "";
  trials.restore(data?.trial);
  restoreWorkspace(data);
  const waiting = restoreLog(data?.log || []);
  if (data?.paused && waiting) {
    pausedRun = { ...data.paused, status: waiting };
    awaitingInput = pausedRun.remaining[0];
  }
  renderBaseline();
  $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
}

function stopConversation() {
  if (!chatRequest) return false;
  $("#chatStatus button")?.click();
  return true;
}

async function switchConversation(id) {
  hideMobile();
  if ($("main").inert) return;
  $("main").inert = true;
  $("#chatControls").disabled = true;
  try {
    await conversations.select(id);
  } finally {
    $("main").inert = false;
    $("#chatControls").disabled = !!chatRequest;
  }
  if (!narrow.matches) question.focus({ preventScroll: true });
}

function editConversation(entry) {
  const dialog = $("#manageChat");
  const form = $("#editChat");
  const confirm = $("#confirmDelete");
  const name = $("#chatName");
  const deleting = value => {
    form.hidden = value;
    confirm.hidden = !value;
    if (dialog.open) (value ? $("#cancelDelete") : name).focus();
  };
  deleting(false);
  name.value = entry.title;
  form.onsubmit = async event => {
    event.preventDefault();
    if (!name.value.trim()) return name.focus();
    await conversations.rename(entry.id, name.value.trim());
    dialog.close();
  };
  $("#deleteChat").onclick = () => deleting(true);
  $("#cancelDelete").onclick = () => deleting(false);
  $("#eraseChat").onclick = async () => {
    await conversations.remove(entry.id);
    dialog.close();
  };
  dialog.showModal();
  name.select();
}

function initializeConversations() {
  conversations = historyController({
    snapshot: snapshotConversation, restore: restoreConversation, stop: stopConversation,
    takeDrafts: () => [...$("#trialDrafts").children],
    warn: () => { $("#historyWarning").hidden = false; },
    fallback: () => t("newChat"),
    render(entries, active) {
      for (const node of document.querySelectorAll("#chatLog [data-product]")) {
        const entry = conversations.entry(node.dataset.product);
        const link = node.querySelector(".source-link");
        if (!entry) {
          const label = document.createElement("summary");
          label.textContent = t("missingSource");
          node.replaceChildren(label);
        } else if (link) link.textContent = entry.title;
      }
      for (const node of document.querySelectorAll("#chatLog [data-source]")) {
        const entry = conversations.entry(node.dataset.source);
        const link = node.querySelector(".source-link");
        if (!entry) node.textContent = t("missingSource");
        else if (link) link.textContent = entry.title;
      }
      renderHistory($("#chatList"), entries, active, switchConversation, editConversation, t);
      $("#chatHeading").textContent = entries.find(entry => entry.id === active)?.title || t("agentName");
    },
  });
  question.addEventListener("input", () => conversations.changed());
  $("#chatLog").addEventListener("change", () => conversations.changed(true));
  $("#recordTrial").addEventListener("click", () => conversations.changed(true));
  for (const dialog of document.querySelectorAll("#viewer, #formula, #memory, #compare")) {
    dialog.addEventListener("close", () => conversations.changed(true));
  }
  window.addEventListener("pagehide", conversations.flush);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) conversations.flush();
  });
  $("main").inert = $("#rail").inert = true;
  $("#chatControls").disabled = true;
  historyReady = conversations.init().finally(() => {
    $("main").inert = $("#rail").inert = false;
    $("#chatControls").disabled = false;
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initializeConversations, { once: true });
} else {
  initializeConversations();
}
