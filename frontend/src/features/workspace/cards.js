import { $ } from "../../components/dom.js";
import { t } from "../../i18n/index.js";
import { renderRecipe } from "../../components/components.mjs";
import { reasonText } from "../formulation/results.js";
import { drawSpectrum } from "../spectrum/plot.js";
import { spectrum } from "../spectrum/spectrum.mjs";

export function showPhotoWarnings(node, warnings) {
  for (const warning of warnings) {
    const note = document.createElement("small");
    note.className = "photo-warning";
    note.textContent = t("photo_" + warning);
    node.append(note);
  }
}

export function createCards(records, pickColor) {
  function resultCard(key, text) {
    const card = document.createElement("section");
    card.className = "inline-result";
    const title = document.createElement("strong");
    title.textContent = t(key);
    card.append(title, text);
    records.set(card, { kind: "card", key, text });
    $("#chatLog").append(card);
    return card;
  }

  function renderColors(card, colors, selectable = false, source = "full_frame") {
    Object.assign(records.get(card), { colors, selectable, source });
    const strip = document.createElement("div");
    strip.className = "inline-colors";
    for (const [hex, label] of colors) {
      const item = document.createElement(selectable ? "button" : "span");
      const paint = document.createElement("i");
      paint.style.backgroundColor = hex;
      item.append(paint, hex, document.createElement("br"), label);
      if (selectable) item.onclick = () => {
        pickColor(hex, colors, source);
      };
      strip.append(item);
    }
    card.append(strip);
  }

  function recipeDetails(card, recipe) {
    records.get(card).recipe = recipe;
    renderRecipe(card, recipe, (recipe.reasons ?? []).map(reasonText), t);
  }

  function recipeCard(result, dominant = false) {
    const rows = result.recipe.filter(row => row.mass_kg > 0);
    const target = result.target.hex;
    const metric = result.delta_e_metric === "CIEDE2000" ? "ΔE00" : "ΔE";
    const summary = result.batch_kg + " kg · " + metric + " " +
      result.delta_e.toFixed(2) + " · $" + result.total_cost.toFixed(2);
    const card = resultCard("formula", summary);
    if (dominant) card.append("\n", t("dominantNote"));
    renderColors(card, [[target, t("target")], [result.predicted.hex, t("predicted")]]);
    recipeDetails(card, { rows, summary, reasons: result.target_reachability?.reasons });
  }

  function showCaption(card, caption) {
    const label = document.createElement("small");
    label.className = "product-caption";
    label.textContent = caption;
    card.querySelector("strong").after(label);
  }

  function paletteCard(file, colors, source, vision, warnings = []) {
    const card = resultCard("extractedPalette", "");
    if (file) {
      Object.assign(records.get(card), { file, vision });
      if (vision?.caption) showCaption(card, vision.caption);
      const img = document.createElement("img");
      img.alt = t("uploadedPreview");
      img.src = URL.createObjectURL(file);
      img.onload = img.onerror = () => URL.revokeObjectURL(img.src);
      card.append(img);
    }
    renderColors(card, colors, true, source);
    records.get(card).warnings = warnings;
    showPhotoWarnings(card, warnings);
  }

  function spectrumCard(raw) {
    const card = resultCard("emission", "");
    records.get(card).spectrum = raw;
    drawSpectrum(card, spectrum(raw));
  }

  return { resultCard, renderColors, recipeCard, recipeDetails, showCaption, paletteCard, spectrumCard };
}
