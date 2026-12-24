const presets = {
  ollama: ["Ollama", "qwen3:8b"],
  lmstudio: ["LM Studio", "local-model"],
  openai: ["OpenAI", "gpt-4.1-mini"],
  qwen: ["Qwen · International", "qwen-plus"],
  "qwen-cn": ["Qwen · 中国", "qwen-plus"],
  deepseek: ["DeepSeek", "deepseek-v4-flash"],
  openrouter: ["OpenRouter", "openai/gpt-4.1-mini"],
};
const local = provider => ["ollama", "lmstudio"].includes(provider);
const valid = id => /^[a-zA-Z0-9_./:+-]{1,160}$/.test(id);
const storageKey = "chromix-local-model";

export function modelSettings(t) {
  const get = id => document.getElementById(id);
  const dialog = get("models");
  const provider = get("provider");
  const model = get("modelId");
  const key = get("providerKey");
  const tools = get("modelTools");
  let active = { provider: "ollama", model: presets.ollama[1], tools: true };
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && local(saved.provider) && typeof saved.model === "string" && valid(saved.model)) {
      active = { provider: saved.provider, model: saved.model, tools: saved.tools !== false };
    }
  } catch { /* Storage is optional. */ }

  for (const [id, [label]] of Object.entries(presets)) provider.add(new Option(label, id));

  function display() {
    get("currentModel").textContent = active.model;
    get("quickModel").textContent = active.model;
    get("quickModel").parentElement.title = presets[active.provider][0] + " · " + active.model;
    get("currentProvider").textContent = presets[active.provider][0];
  }

  function edit() {
    const id = provider.value;
    const same = id === active.provider;
    model.value = same ? active.model : presets[id][1];
    tools.checked = !same || active.tools;
    key.value = "";
    key.placeholder = same && active.key ? t("keyExists") : "";
    get("keyGroup").hidden = local(id);
    get("modelNotice").textContent = t(local(id) ? "localNotice" : "cloudNotice");
    get("modelError").textContent = "";
    if (id === "ollama") model.setAttribute("list", "installed");
    else model.removeAttribute("list");
  }

  provider.onchange = edit;
  dialog.onclose = () => { key.value = ""; };
  get("modelForm").onsubmit = event => {
    event.preventDefault();
    const id = provider.value;
    const selected = model.value.trim();
    const token = key.value.trim() || (id === active.provider ? active.key : "");
    if (!valid(selected)) {
      get("modelError").textContent = t("error_model_config");
      return;
    }
    if (!local(id) && !/^[!-~]{1,4096}$/.test(token || "")) {
      get("modelError").textContent = t("error_model_key");
      return;
    }
    active = { provider: id, model: selected, tools: tools.checked };
    if (local(id)) {
      try { localStorage.setItem(storageKey, JSON.stringify(active)); } catch { /* Tab only. */ }
    } else active.key = token;
    display();
    dialog.close();
  };
  display();

  return {
    async open() {
      provider.value = active.provider;
      edit();
      try {
        const response = await fetch("/api/models/local");
        const { models } = await response.json();
        get("installed").replaceChildren(...models.map(id => new Option(id, id)));
      } catch { /* Model IDs can always be typed. */ }
    },
    headers() {
      const headers = {
        "Content-Type": "application/json",
        "X-Chromix-Provider": active.provider,
        "X-Chromix-Model": active.model,
        "X-Chromix-Tools": active.tools ? "on" : "off",
      };
      if (active.key) headers["X-Chromix-Key"] = active.key;
      return headers;
    },
  };
}
