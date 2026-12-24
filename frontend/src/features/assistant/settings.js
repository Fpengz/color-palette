import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";

const settingsKey = "chromix-lab-settings";
const promptField = $("#systemPrompt");
const memoryField = $("#chatMemory");
const depthField = $("#chatDepth");
export const settingsStatus = $("#settingsStatus");

function loadSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem(settingsKey));
    if (saved && typeof saved.system_prompt === "string" && saved.system_prompt.length <= 800
        && typeof saved.memory === "string" && saved.memory.length <= 800
        && [0, 1, 2, 3].includes(saved.depth)) return saved;
  } catch {
    // Private browsing may disable persistent storage.
  }
  return { system_prompt: "", memory: "", depth: 3 };
}

export let preferences = loadSettings();

export function displaySettings() {
  promptField.value = preferences.system_prompt || t("promptDefault");
  memoryField.value = preferences.memory;
  depthField.value = preferences.depth;
  $("#captionModel").value = preferences.captionModel ?? "qwen3-vl:4b";
  $("#autoRecall").checked = preferences.recall !== false;
  $("#cloudRecall").checked = preferences.cloudRecall === true;
  settingsStatus.textContent = "";
}

export function initializeSettings(resetContext, forgetTrials) {
  function saveSettings(forget) {
    const prompt = promptField.value.trim();
    const next = { ...preferences };
    if (forget) next.memory = "";
    else if ($("#memory").open) next.memory = memoryField.value.trim();
    else {
      next.system_prompt = prompt === t("promptDefault") ? "" : prompt;
      next.depth = Number(depthField.value);
      next.captionModel = $("#captionModel").value.trim();
      next.recall = $("#autoRecall").checked;
      next.cloudRecall = $("#cloudRecall").checked;
    }
    try {
      if (forget) forgetTrials();
      localStorage.setItem(settingsKey, JSON.stringify(next));
    } catch {
      settingsStatus.textContent = t("settingsError");
      return;
    }
    preferences = next;
    resetContext();
    if (forget) memoryField.value = "";
    else displaySettings();
    settingsStatus.textContent = t(forget ? "settingsForgot" : "settingsSaved");
  }

  $("#chatSettings").oninput = () => { settingsStatus.textContent = t("settingsDirty"); };
  $("#saveSettings").onclick = () => saveSettings(false);
  $("#forgetMemory").onclick = () => saveSettings(true);
  $("#defaultPrompt").onclick = () => {
    promptField.value = t("promptDefault");
    settingsStatus.textContent = t("settingsDirty");
  };

  $("#saveMemory").onclick = () => saveSettings(false);
}
