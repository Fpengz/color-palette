// A target-space screening radius, never a customer acceptance tolerance.
export function recallTrials(records, target) {
  const distance = row => Math.hypot(...row.target.map((v, i) => v - target[i]));
  return records.filter(row => distance(row) <= 3)
    .sort((a, b) => distance(a) - distance(b) || b.time - a.time)
    .slice(0, 2);
}

export function trialMemory(t, onDelete, modelHeaders, trialSource, onConfirm) {
  const key = "chromix-confirmed-trials-v1";
  const get = id => document.getElementById(id);
  const status = get("trialStatus");
  const drafts = get("trialDrafts");
  const record = get("recordTrial");
  let current = null;
  let notes = [];
  let prior = null;
  let busy = false;
  let matches = [];

  function read() {
    const rows = JSON.parse(localStorage.getItem(key) || "[]");
    if (!Array.isArray(rows)) throw new Error();
    return rows;
  }

  function evidence(row) {
    const lab = values => values.map(v => +v.toFixed(4)).join(", ");
    const before = row.before == null ? "" : row.before.toFixed(3) + " → ";
    return new Date(row.time).toLocaleDateString() + " · " +
      t("labTarget") + " (" + lab(row.target) + ") · " +
      t("labMeasured") + " (" + lab(row.measured) + ") · ΔE00 " + before + row.score.toFixed(3);
  }

  function button(key, action) {
    const element = document.createElement("button");
    element.type = "button";
    element.textContent = t(key);
    element.onclick = action;
    return element;
  }

  function refresh() {
    matches = [];
    const library = get("trialLibrary");
    const recall = get("trialRecall");
    library.replaceChildren();
    recall.replaceChildren();
    try {
      const rows = read();
      get("trialCount").textContent = rows.length;
      matches = current ? recallTrials(rows, current.target) : [];
      if (matches.length) recall.textContent = t("trialMatched");
      for (const row of rows) {
        const item = document.createElement("article");
        item.dataset.trialId = row.id;
        item.textContent = evidence(row) + "\n" + row.note;
        if (matches.includes(row)) recall.append(item.cloneNode(true));
        item.append(button("trialDelete", () => {
          try {
            localStorage.setItem(key, JSON.stringify(read().filter(r => r.id !== row.id)));
            onDelete();
            refresh();
          } catch {
            status.textContent = t("settingsError");
          }
        }));
        library.append(item);
      }
    } catch {
      status.textContent = t("settingsError");
    }
  }

  function enable() {
    record.disabled = !current || busy || current.recorded;
  }

  record.onclick = async () => {
    if (record.disabled) return;
    const snapshot = current;
    snapshot.recorded = true;
    enable();
    const row = { ...snapshot, ...trialSource(), id: crypto.randomUUID(), time: Date.now(), before: prior?.score };
    prior = snapshot;
    const panel = document.createElement("article");
    const label = document.createElement("label");
    label.textContent = t("trialReview") + "\n" + evidence(row);
    const field = document.createElement("textarea");
    field.maxLength = 300;
    field.rows = 3;
    field.placeholder = t("trialHint");
    label.append(field);
    const info = document.createElement("p");
    const save = button("trialConfirm", () => {
      if (!field.value.trim()) {
        field.focus();
        return;
      }
      try {
        localStorage.setItem(key, JSON.stringify([{ ...row, note: field.value.trim() }, ...read()]));
        panel.remove();
        refresh();
        onConfirm();
        status.textContent = t("trialSaved");
      } catch {
        info.textContent = t("settingsError");
      }
    });
    const controller = new AbortController();
    if (notes.length) {
      const source = document.createElement("details");
      const title = document.createElement("summary");
      title.textContent = t("trialSources");
      source.append(title, notes.join("\n"));
      panel.append(source);
    }
    panel.append(label, info, save, button("trialDiscard", () => {
      controller.abort();
      snapshot.recorded = false;
      panel.remove();
      enable();
    }));
    drafts.prepend(panel);
    status.textContent = "";
    if (!notes.length) {
      info.textContent = t("trialNoFacts");
      field.focus();
      return;
    }
    field.disabled = save.disabled = true;
    info.textContent = t("trialThinking");
    try {
      const response = await fetch("/api/lab/summary", {
        method: "POST", signal: controller.signal,
        headers: modelHeaders(),
        body: JSON.stringify({ notes, locale: document.documentElement.lang.startsWith("zh") ? "zh" : "en" }),
      });
      if (!response.ok) throw new Error();
      field.value = (await response.json()).draft;
      info.textContent = field.value ? t("trialVerify") : t("trialNoFacts");
    } catch {
      info.textContent = t("trialOffline");
    } finally {
      field.disabled = save.disabled = false;
    }
  };

  window.addEventListener("storage", event => {
    if (event.key === key || event.key === null) refresh();
  });
  return {
    confirmed() {
      try {
        return read().map(row => ({ ...row, text: evidence(row) + "\n" + row.note }));
      } catch { return []; }
    },
    snapshot() { return { current, notes, prior }; },
    restore(state) {
      current = state?.current || null;
      prior = state?.prior || null;
      notes = state?.notes || [];
      status.textContent = "";
      enable();
      refresh();
    },
    setSample(sample) {
      current = sample;
      enable();
      refresh();
    },
    reset() { notes = []; },
    resetTarget() { prior = null; },
    busy(value) { busy = value; enable(); },
    observe(text) { notes = [...notes, text].slice(-8); },
    forget() { localStorage.removeItem(key); refresh(); },
    context() {
      return matches.map(row => "Confirmed trial " + evidence(row) + ": " + row.note).join("\n");
    },
  };
}
