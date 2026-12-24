function element(tag, text = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function preview(row, file, t) {
  const item = element("div");
  item.className = "source-preview";
  if (file) {
    const image = element("img");
    image.alt = file.name;
    image.src = URL.createObjectURL(file);
    image.onload = image.onerror = () => URL.revokeObjectURL(image.src);
    item.append(image);
  }
  const body = element("div");
  const key = row.confirmed ? "confirmedSource" : row.type === "viewer" ? "extractedPalette" : row.type;
  body.append(element("strong", (key === "message" ? row.prompt : t(key)) +
    (row.fileName && row.type === "viewer" ? " · " + row.fileName : "")));
  if (row.text) body.append(element("div", row.text));
  if (row.colors?.length) {
    const colors = element("div");
    colors.className = "source-colors";
    for (const [i, color] of row.colors.entries()) {
      const label = row.type === "formula" ? t(i ? "predicted" : "target") + " " : "";
      const chip = element("span", label + color);
      const paint = element("i");
      paint.style.backgroundColor = color;
      chip.prepend(paint);
      colors.append(chip);
    }
    body.append(colors);
  }
  item.append(body);
  return item;
}

export function renderSources(node, refs, conversations, trials, jump, t) {
  node.className = "recall";
  node.replaceChildren(element("strong", t("recalled")));
  for (const ref of refs) {
    const source = element("article");
    source.dataset.source = ref.id;
    node.append(source);
    async function resolve() {
      const match = await conversations.resolve(ref, trials.confirmed());
      const rows = match?.items || [];
      const data = rows.some(row => row.image) && await conversations.load(ref.id);
      const entry = conversations.entry(ref.id);
      if (!entry || !rows.length) {
        source.textContent = t("missingSource");
        return;
      }
      const link = element("button", entry.title);
      link.type = "button";
      link.className = "source-link";
      link.onclick = () => jump(ref.id, rows[0]);
      source.replaceChildren(link, ...rows.map(row => preview(row, data?.log?.[row.position]?.file, t)));
    }
    resolve().catch(() => { source.textContent = t("missingSource"); });
  }
}
