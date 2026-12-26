import { html, render } from "lit-html";
import {
  createElement, MessageSquare, Ellipsis, PanelLeft, Plus, X, ArrowUp, ArrowUpRight, Image, Layers,
  Sparkles, AudioLines, Blend, FlaskConical, Settings2, Cpu, Paperclip, ChevronDown,
  CircleCheck, LoaderCircle, TriangleAlert, Copy, Check, Search, Keyboard, Globe,
  CirclePause, CircleStop, CircleHelp, WandSparkles, Pipette, CornerDownLeft, ClipboardList,
} from "lucide";

const icons = {
  panel: PanelLeft, plus: Plus, close: X, send: ArrowUp, arrow: ArrowUpRight,
  records: ClipboardList, viewer: Image, memory: Layers, skills: WandSparkles, emission: AudioLines,
  compare: Blend, formula: FlaskConical, settings: Settings2, cpu: Cpu,
  attach: Paperclip, down: ChevronDown, search: Search, keyboard: Keyboard,
  globe: Globe, help: CircleHelp, agent: Sparkles, enter: CornerDownLeft,
  stepDone: CircleCheck, stepRunning: LoaderCircle, stepFailed: TriangleAlert,
  stepWaiting: CirclePause, stepResumed: CircleCheck, stepStopped: CircleStop,
};

export function mountIcons() {
  for (const node of document.querySelectorAll("[data-icon]")) {
    node.replaceChildren(createElement(icons[node.dataset.icon]));
  }
}

export function updateStep(row, title, state, label) {
  row.dataset.state = state;
  render(html`<b>${title}</b><span>${createElement(icons[state])}${label}</span>`, row);
}

export function renderRecipe(card, { rows, summary }, reasons, t) {
  const content = document.createElement("div");
  content.className = "recipe-details";
  const amount = row => row.mass_kg.toFixed(4) + " kg";
  const copy = async event => {
    const button = event.currentTarget;
    try {
      const lines = rows.map(row => row.name + "\t" + amount(row));
      await navigator.clipboard.writeText([summary, ...lines, t("modelNote")].join("\n"));
      button.replaceChildren(createElement(Check), t("copiedRecipe"));
    } catch {
      button.textContent = t("copyFailed");
    }
    setTimeout(() => button.replaceChildren(createElement(Copy), t("copyRecipe")), 2300);
  };
  render(html`
    ${reasons.map(reason => html`<small class="recipe-reason">${reason}</small>`)}
    <table class="mix-list">
      <thead><tr><th>${t("material")}</th><th>${t("share")}</th><th>${t("mass")}</th></tr></thead>
      <tbody>${rows.map(row => html`
        <tr><th scope="row"><i style=${"background:" + row.color}></i>${row.name}</th>
          <td>${row.percentage.toFixed(2)}%</td><td>${amount(row)}</td></tr>
      `)}</tbody>
    </table>
    <button class="copy-recipe" @click=${copy}>${createElement(Copy)}${t("copyRecipe")}</button>
    <small>${t("modelNote")}</small>
  `, content);
  card.append(content);
}

export function renderContext(box, items, remove) {
  render(html`${items.map(({ id, title, label }) => html`
    <button type="button" aria-label=${label} title=${label} @click=${() => remove(id)}>
      ${createElement(icons[id] || Pipette)}${title}${createElement(X)}
    </button>
  `)}`, box);
}

export function setupSearch(dialog, t) {
  const input = dialog.querySelector("input");
  const list = [...dialog.querySelectorAll("[data-open]")];
  const empty = dialog.querySelector("[role=status]");
  const aliases = {
    viewer: "image photo upload palette hex picture png jpg 图片 照片 上传 色板",
    compare: "lab delta e ΔE contrast difference 对比 色差",
    emission: "spectrum spectral peak wavelength light csv 光谱 波长 峰值",
    formula: "recipe pigment batch mix inventory 配方 调色 库存",
  };
  function filter() {
    const query = input.value.trim().toLowerCase();
    for (const button of list) {
      button.hidden = !(button.textContent + " " + button.dataset.open + " " + aliases[button.dataset.open]).toLowerCase().includes(query);
    }
    empty.textContent = list.every(button => button.hidden) ? t("noSkills") : "";
  }
  input.oninput = filter;
  dialog.addEventListener("close", () => { input.value = ""; filter(); });
  dialog.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229) return;
    const visible = list.filter(button => !button.hidden);
    if (event.key === "Enter" && event.target === input) visible[0]?.click();
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    const elements = [input, ...visible];
    const i = elements.indexOf(event.target) + (event.key === "ArrowDown" ? 1 : -1);
    elements[(i + elements.length) % elements.length].focus();
  });
}

export function renderHistory(list, entries, active, select, edit, t) {
  render(html`${entries.length ? entries.map(entry => html`
    <div class="history-item">
      <button class="history-open" title=${entry.title} aria-current=${entry.id === active ? "true" : "false"}
        @click=${() => select(entry.id)}>
        ${createElement(entry.hasImage ? Image : MessageSquare)}
        <span>${entry.title}</span>
      </button>
      <button class="history-more" aria-label=${t("manageChat") + " · " + entry.title}
        @click=${() => edit(entry)}>${createElement(Ellipsis)}</button>
    </div>
  `) : html`<p>${t("emptyChats")}</p>`}`, list);
}
