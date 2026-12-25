import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";
import { cleanShop, shopFacts } from "./shop.mjs";

const settingsKey = "chromix-lab-settings";
const promptField = $("#systemPrompt");
const memoryField = $("#chatMemory");
const depthField = $("#chatDepth");
const shopFields = Object.fromEntries(shopFacts.map(item => [item, $(`#shopSetup [name=${item}]`)]));
export const settingsStatus = $("#settingsStatus");

function loadSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem(settingsKey));
    if (saved && typeof saved.system_prompt === "string" && saved.system_prompt.length <= 800
        && typeof saved.memory === "string" && saved.memory.length <= 800
        && [0, 1, 2, 3].includes(saved.depth)) {
      const skipped = Array.isArray(saved.shopSkipped) ? saved.shopSkipped : [];
      return { ...saved, shop: cleanShop(saved.shop), shopSkipped: skipped };
    }
  } catch {
    // Private browsing may disable persistent storage.
  }
  return { system_prompt: "", memory: "", depth: 3, shop: {}, shopSkipped: [] };
}

export let preferences = loadSettings();

function store(next) {
  localStorage.setItem(settingsKey, JSON.stringify(next));
  preferences = next;
}

// An empty value clears the fact. Returns false when the browser cannot store it.
export function saveShopFact(item, value) {
  try {
    store({ ...preferences, shop: cleanShop({ ...preferences.shop, [item]: value }) });
  } catch {
    return false;
  }
  shopFields[item].value = preferences.shop[item] || "";
  return true;
}

export function skipShopFact(item) {
  try {
    store({ ...preferences, shopSkipped: [...preferences.shopSkipped, item] });
  } catch { /* It may ask again in the next chat. */ }
}

export function displaySettings() {
  promptField.value = preferences.system_prompt;
  for (const item of shopFacts) shopFields[item].value = preferences.shop[item] || "";
  memoryField.value = preferences.memory;
  depthField.value = preferences.depth;
  $("#captionModel").value = preferences.captionModel ?? "qwen3-vl:4b";
  $("#autoRecall").checked = preferences.recall !== false;
  $("#cloudRecall").checked = preferences.cloudRecall === true;
  settingsStatus.textContent = "";
}

export function initializeSettings(resetContext, forgetTrials) {
  function saveSettings(forget) {
    const next = { ...preferences };
    if (forget) Object.assign(next, { memory: "", shop: {}, shopSkipped: [] });
    else if ($("#memory").open) {
      next.memory = memoryField.value.trim();
      next.shop = cleanShop(Object.fromEntries(shopFacts.map(item => [item, shopFields[item].value])));
    } else {
      next.system_prompt = promptField.value.trim();
      next.depth = Number(depthField.value);
      next.captionModel = $("#captionModel").value.trim();
      next.recall = $("#autoRecall").checked;
      next.cloudRecall = $("#cloudRecall").checked;
    }
    try {
      if (forget) forgetTrials();
      store(next);
    } catch {
      settingsStatus.textContent = t("settingsError");
      return;
    }
    resetContext();
    displaySettings();
    settingsStatus.textContent = t(forget ? "settingsForgot" : "settingsSaved");
  }

  $("#chatSettings").oninput = () => { settingsStatus.textContent = t("settingsDirty"); };
  $("#saveSettings").onclick = () => saveSettings(false);
  $("#forgetMemory").onclick = () => saveSettings(true);
  $("#saveMemory").onclick = () => saveSettings(false);
}
