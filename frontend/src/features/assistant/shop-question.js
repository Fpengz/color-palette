import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";
import { preferences, saveShopFact, skipShopFact } from "./settings.js";
import { nextFact } from "./shop.mjs";

// Learn the shop one short question at a time, once per chat and only after an answer.
const form = $("#shopAsk");
let asked = false;

export function hide() {
  form.hidden = true;
}

export function reset() {
  asked = false;
  hide();
}

export function ask() {
  const item = nextFact(preferences.shop, preferences.shopSkipped);
  if (asked || !item) return;
  asked = true;
  form.dataset.item = item;
  form.querySelector("label").textContent = t("shopAsk_" + item);
  form.answer.value = "";
  form.answer.placeholder = t("shopExample_" + item);
  form.hidden = false;
}

// Keep an open question in the page's language.
export function translate() {
  if (form.hidden) return;
  form.querySelector("label").textContent = t("shopAsk_" + form.dataset.item);
  form.answer.placeholder = t("shopExample_" + form.dataset.item);
}

form.onsubmit = event => {
  event.preventDefault();
  const value = form.answer.value.trim();
  if (!value) return form.answer.focus();
  if (saveShopFact(form.dataset.item, value)) hide();
  else form.querySelector("label").textContent = t("settingsError");
};
$("#shopSkip").onclick = () => {
  skipShopFact(form.dataset.item);
  hide();
};
