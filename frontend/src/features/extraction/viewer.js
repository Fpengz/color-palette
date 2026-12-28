import { imageBoundsFor, selectionPointFor, roiFromSelection } from "./target-workflow.mjs";
import { targetWorkflow, setTarget, updateCalculateState } from "./target.js";
import { responseError } from "../../api/client.js";
import { $ } from "../../components/dom.js";
import { showPhotoWarnings } from "../workspace/cards.js";
import { t, currentLocale } from "../../i18n/index.js";

let imageTask = 0;
export let currentFile = null;
export let currentExtraction = null;
let objectUrl = null;

const dropzone = $("#dropzone");
const imageInput = $("#imageInput");
const preview = $("#preview");
const roiSelection = $("#roiSelection");
const roiBox = $("#roiBox");
const fullFramePalette = $("#fullFramePalette");
const selectRegion = $("#selectRegion");
["dragenter", "dragover"].forEach(event => dropzone.addEventListener(event, e => { e.preventDefault(); dropzone.classList.add("drag"); }));
["dragleave", "drop"].forEach(event => dropzone.addEventListener(event, e => { e.preventDefault(); dropzone.classList.remove("drag"); }));
dropzone.addEventListener("drop", e => {
  if (!targetWorkflow.snapshot().selectionMode) analyzeImage(e.dataTransfer.files[0]);
});
imageInput.addEventListener("change", e => analyzeImage(e.target.files[0]));
dropzone.addEventListener("keydown", e => {
  if (!targetWorkflow.snapshot().selectionMode && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    imageInput.click();
  }
});

function setSelectionMode(active) {
  const state = targetWorkflow.setSelectionMode(active);
  roiSelection.classList.toggle("active", active);
  roiSelection.setAttribute("aria-hidden", String(!active));
  selectRegion.classList.toggle("active", active || currentExtraction?.source === "roi");
  return state;
}

function clearRoiBox() {
  roiSelection.classList.remove("has-box");
  roiBox.removeAttribute("style");
}

function imageBounds() {
  const imageWidth = currentExtraction?.original_width || preview.naturalWidth;
  const imageHeight = currentExtraction?.original_height || preview.naturalHeight;
  const container = dropzone.getBoundingClientRect();
  return imageBoundsFor(imageWidth, imageHeight, container);
}

function selectionPoint(event, bounds) {
  return selectionPointFor(event, bounds);
}

function drawRoiBox(start, end, bounds) {
  const left = Math.min(start.x, end.x) - bounds.container.left;
  const top = Math.min(start.y, end.y) - bounds.container.top;
  const width = Math.abs(end.x - start.x);
  const height = Math.abs(end.y - start.y);
  roiBox.style.left = `${left}px`;
  roiBox.style.top = `${top}px`;
  roiBox.style.width = `${width}px`;
  roiBox.style.height = `${height}px`;
  roiSelection.classList.add("has-box");
}

roiSelection.addEventListener("pointerdown", event => {
  if (!targetWorkflow.snapshot().selectionMode) return;
  const bounds = imageBounds();
  if (!bounds) return;
  const roiStart = targetWorkflow.setRoiStart(selectionPoint(event, bounds)).roiStart;
  drawRoiBox(roiStart, roiStart, bounds);
  roiSelection.setPointerCapture(event.pointerId);
  event.preventDefault();
});
roiSelection.addEventListener("pointermove", event => {
  const state = targetWorkflow.snapshot();
  if (!state.selectionMode || !state.roiStart) return;
  const bounds = imageBounds();
  if (bounds) drawRoiBox(state.roiStart, selectionPoint(event, bounds), bounds);
});
roiSelection.addEventListener("pointerup", event => {
  const state = targetWorkflow.snapshot();
  if (!state.selectionMode || !state.roiStart) return;
  const bounds = imageBounds();
  if (!bounds) return;
  const end = selectionPoint(event, bounds);
  const imageWidth = currentExtraction?.original_width || preview.naturalWidth;
  const imageHeight = currentExtraction?.original_height || preview.naturalHeight;
  const roi = roiFromSelection(state.roiStart, end, bounds, imageWidth, imageHeight);
  if (!roi) {
    clearRoiBox();
    setSelectionMode(true);
    return;
  }
  setSelectionMode(false);
  analyzeImage(currentFile, roi);
  event.preventDefault();
});
roiSelection.addEventListener("pointercancel", () => {
  // The system can take a touch away. Drop the half-drawn box and let the operator try again.
  if (!targetWorkflow.snapshot().selectionMode) return;
  clearRoiBox();
  targetWorkflow.setRoiStart(null);
});

function renderPalette(colors, source) {
  targetWorkflow.setDisplayedPaletteSource(source);
  const swatches = $("#swatches");
  swatches.innerHTML = "";
  colors.forEach(color => {
    const button = document.createElement("button");
    button.className = "swatch";
    button.style.background = color.hex;
    button.style.color = color.text_color;
    button.dataset.share = `${color.share}%`;
    button.title = `${t("targetColor")}: ${color.hex}`;
    button.addEventListener("click", () => setTarget(color.hex, color, source));
    swatches.appendChild(button);
  });
  fullFramePalette.classList.toggle("active", source === "full_frame");
  selectRegion.classList.toggle("active", source === "roi" || targetWorkflow.snapshot().selectionMode);
}

function imageMetaText(data, source) {
  const sourceLabel = source === "roi" ? t("selectedRegionMeta") : t("fullFrameMeta");
  const palette = source === "roi" ? data : data.full_frame;
  return `${data.original_width} × ${data.original_height} · ${sourceLabel} · ${palette.analyzed_pixels.toLocaleString(currentLocale === "zh" ? "zh-CN" : "en-US")} ${t("pixels")}`;
}

function describePalette(source) {
  const { capture_quality: quality } = source === "roi" ? currentExtraction : currentExtraction.full_frame;
  $("#imageMeta").textContent = imageMetaText(currentExtraction, source);
  $("#selectionHelp").textContent = source === "roi" ? t("regionHelp") : t("fullFrameHelp");
  $("#photoWarnings").replaceChildren();
  // Extractions saved in older chats have no quality report.
  showPhotoWarnings($("#photoWarnings"), quality?.warnings || []);
}

export function showPalette(source) {
  if (!currentExtraction) return;
  const palette = source === "roi" ? currentExtraction.palette : currentExtraction.full_frame.palette;
  renderPalette(palette, source);
  describePalette(source);
}

async function analyzeImage(file, roi = null) {
  if (!file) return;
  showViewer();
  currentExtraction = null;
  $("#swatches").replaceChildren();
  $("#useImage").disabled = true;
  $("#imageMeta").textContent = "…";
  $("#photoWarnings").replaceChildren();
  const task = ++imageTask;
  imageInput.value = "";
  currentFile = file;
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  $("#imageError").textContent = "";
  objectUrl = URL.createObjectURL(file);
  preview.src = objectUrl;
  $("#targetSource").textContent = t("noImageTarget");
  targetWorkflow.resetForNewImage();
  updateCalculateState();
  fullFramePalette.disabled = true;
  selectRegion.disabled = true;
  if (!roi) clearRoiBox();
  setSelectionMode(false);
  dropzone.classList.add("has-image", "loading");
  const form = new FormData();
  form.append("file", file);
  form.append("colors", "5");
  if (roi) {
    form.append("roi_x", roi.x);
    form.append("roi_y", roi.y);
    form.append("roi_width", roi.width);
    form.append("roi_height", roi.height);
  }
  try {
    const response = await fetch("/api/extract", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(responseError(data, t("couldNotAnalyze")));
    if (task !== imageTask) return;
    $("#useImage").disabled = false;
    currentExtraction = data;
    renderPalette(data.palette, data.source);
    describePalette(data.source);
    fullFramePalette.disabled = false;
    selectRegion.disabled = false;
  } catch (error) {
    if (task !== imageTask) return;
    $("#imageMeta").textContent = t("awaitingImage");
    $("#imageError").textContent = error.message;
    dropzone.classList.remove("has-image");
  } finally {
    if (task === imageTask) dropzone.classList.remove("loading");
  }
}

fullFramePalette.addEventListener("click", () => {
  if (!currentExtraction) return;
  setSelectionMode(false);
  clearRoiBox();
  showPalette("full_frame");
});

selectRegion.addEventListener("click", () => {
  if (!currentFile) {
    $("#selectionHelp").textContent = t("uploadBeforeRegion");
    return;
  }
  clearRoiBox();
  const selectionMode = !targetWorkflow.snapshot().selectionMode;
  setSelectionMode(selectionMode);
  $("#selectionHelp").textContent = selectionMode ? t("dragRegion") : t("cancelRegion");
});

export function loadViewer(viewer, target) {
  imageTask++;
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  currentFile = viewer?.file || null;
  currentExtraction = viewer?.extraction || null;
  objectUrl = currentFile ? URL.createObjectURL(currentFile) : null;
  preview.removeAttribute("src");
  if (objectUrl) preview.src = objectUrl;
  dropzone.classList.remove("loading");
  dropzone.classList.toggle("has-image", !!currentFile);
  clearRoiBox();
  setSelectionMode(false);
  targetWorkflow.resetForNewImage();
  fullFramePalette.disabled = selectRegion.disabled = $("#useImage").disabled = !currentExtraction;
  $("#swatches").replaceChildren();
  $("#imageMeta").textContent = t("awaitingImage");
  $("#selectionHelp").textContent = t("selectionHelp");
  $("#photoWarnings").replaceChildren();
  if (currentExtraction) showPalette(viewer.source);
  setTarget(target?.hex || "#D8503F", null, target?.source || "manual");
  if (!target) {
    targetWorkflow.resetForNewImage();
    if (currentExtraction) {
      targetWorkflow.setDisplayedPaletteSource(viewer.source);
      $("#targetSource").textContent = t("noImageTarget");
    }
    updateCalculateState();
  }
}

let showViewer;
export function initializeViewer(openPanel) {
  showViewer = () => openPanel("viewer");
  fullFramePalette.disabled = true;
  selectRegion.disabled = true;
}
