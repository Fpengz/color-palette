// Keep visual search independent of the chat provider and its credentials.
export const version = "mobilenetv2-12-pool-v1";

export function productRequest(text) {
  return /\bfind (?:visually )?similar(?: ones)?[.!? ]*$/i.test(text) ||
    /compare.*(?:previous|past|other).*(?:product|photo|image|picture|chat)/i.test(text) ||
    /(?:similar|matching|related|like this).*(?:product|item|photo|image|picture|object|design)/i.test(text) ||
    /(?:product|image|photo|picture|this|matches).*(?:similar|like this)/i.test(text) ||
    /(?:相似|类似|同款|近似).*(?:产品|图片|商品|照片|款式)|找同款|对比.*(?:之前|历史).*(?:产品|照片|图片)/.test(text);
}

export async function encode(file, signal, captionModel = "", locale = "en") {
  const form = new FormData();
  form.append("file", file);
  if (captionModel) form.append("caption_model", captionModel);
  form.append("locale", locale);
  const response = await fetch("/api/vision", { method: "POST", body: form, signal });
  if (!response.ok) throw new Error("vision");
  const data = await response.json();
  if (data.version !== version || !data.vector?.length || !data.vector.every(Number.isFinite)) {
    throw new Error("vision");
  }
  return data;
}

export function similarity(a, b) {
  if (!a || !b || a.version !== b.version || a.vector.length !== b.vector.length) return 0;
  let dot = 0, aa = 0, bb = 0;
  for (const [i, x] of a.vector.entries()) {
    const y = b.vector[i];
    dot += x * y;
    aa += x * x;
    bb += y * y;
  }
  return Math.min(1, dot / Math.sqrt(aa * bb)) || 0;
}

export function rankProducts(query, candidates) {
  const best = new Map();
  for (const { id, position, embedding } of candidates) {
    const score = similarity(query, embedding);
    if (score >= 0.72 && score > (best.get(id)?.score || 0)) best.set(id, { id, position, score });
  }
  return [...best.values()].sort((a, b) => b.score - a.score).slice(0, 3);
}

// Associate results within one image's span. A new upload ends that span.
export function product(log, position, trials, id) {
  const image = log[position];
  if (!image?.file) return null;
  const end = log.findIndex((row, i) => i > position && row.file);
  const rows = log.slice(position + 1, end < 0 ? undefined : end);
  const recipe = rows.findLast(row => row.recipe && image.colors.some(([hex]) =>
    hex.toLowerCase() === row.colors?.[0][0].toLowerCase()));
  const reading = rows.findLast(row => row.key === "compare" && !row.colors);
  const confirmed = trials.find(trial => !trial.digital && trial.conversationId === id && (
    trial.imagePosition === position || (trial.imagePosition == null && reading?.readings &&
    trial.measured.every((v, i) => v === reading.readings.measured[i] && trial.target[i] === reading.readings.target[i]))
  ));
  return {
    image, recipe, trial: confirmed?.text || reading?.text?.split("\n").slice(0, 3).join("\n"),
    confirmed: !!confirmed,
  };
}

export function ingredientShares(recipe) {
  const rows = recipe?.recipe.rows || [];
  const total = rows.reduce((sum, row) => sum + row.mass_kg, 0);
  return new Map(rows.map(row => [row.name, total ? 100 * row.mass_kg / total : 0]));
}

// Model follow-ups use the same image span as the card, without pixels or vectors.
export function productEvidence(item, score) {
  const { image, recipe, trial, confirmed } = item;
  const items = [{
    type: "viewer", fileName: image.file.name, colors: image.colors.map(([color]) => color),
    text: ["Visual similarity " + score.toFixed(2), image.vision?.caption].filter(Boolean).join(" · "),
  }];
  if (recipe) {
    const shares = [...ingredientShares(recipe)].map(([name, value]) => name + " " + value.toFixed(2) + "%");
    items.push({ type: "formula", colors: recipe.colors.map(([color]) => color),
      text: recipe.recipe.summary + "\n" + shares.join(", ") });
  }
  if (trial) items.push({ type: "compare", confirmed, text: trial });
  return items;
}

function element(tag, text = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function photo({ image }) {
  const box = element("div");
  const img = element("img");
  img.alt = image.file.name;
  img.src = URL.createObjectURL(image.file);
  img.onload = img.onerror = () => URL.revokeObjectURL(img.src);
  box.append(img, element("b", image.vision?.caption || image.file.name));
  const strip = element("div");
  strip.className = "product-colors";
  for (const [color, share] of image.colors) {
    const swatch = element("span");
    swatch.style.backgroundColor = color;
    swatch.style.flexGrow = parseFloat(share) || 1;
    swatch.title = color + " · " + share;
    strip.append(swatch);
  }
  box.append(strip, element("small", image.colors.map(([hex]) => hex).join("  ")));
  return box;
}

function compare(box, left, right, t) {
  const grid = element("div");
  grid.className = "product-grid";
  const pair = (a, b) => grid.append(a, b);
  const heading = key => grid.append(element("strong", t(key)));
  pair(element("b", t("thisProduct")), element("b", t("pastProduct")));
  pair(photo(left), photo(right));
  const shared = left.image.colors.filter(([hex]) => right.image.colors.some(([other]) => other === hex));
  grid.append(element("small", t("sharedSwatches") + " " + shared.length));
  heading("productMix");
  const summary = item => element("div", item.recipe ?
    item.recipe.colors[0][0] + " · " + item.recipe.recipe.summary : t("noRecipe"));
  pair(summary(left), summary(right));
  const a = ingredientShares(left.recipe), b = ingredientShares(right.recipe);
  const portion = (values, key) => element("span", values.size ? (values.get(key) || 0).toFixed(2) + "%" : "—");
  for (const key of new Set([...a.keys(), ...b.keys()])) {
    const line = element("div");
    line.className = "product-ingredient";
    line.append(portion(a, key), element("span", key), portion(b, key));
    grid.append(line);
  }
  heading("productTrials");
  const trial = item => {
    const node = element("div");
    if (item.confirmed) node.append(element("b", t("confirmedSource")));
    node.append(item.trial || t("noTrial"));
    return node;
  };
  pair(trial(left), trial(right));
  box.append(grid);
}

export async function renderProducts(node, record, current, conversations, trials, jump, t) {
  node.className = "products";
  const left = product(current, record.position, trials, record.id);
  if (!left) return;
  const header = element("strong", t("similarProducts"));
  node.replaceChildren(header);
  if (record.skipped) node.append(element("small", t("partialSearch")));
  if (!record.matches.length) node.append(element("div", t("noProduct")));
  for (const [i, match] of record.matches.entries()) {
    const box = element("details");
    box.open = !i;
    box.dataset.product = match.id;
    node.append(box);
    try {
      const data = await conversations.load(match.id);
      if (!header.isConnected) return;
      const right = data && product(data.log, match.position, trials, match.id);
      const source = conversations.entry(match.id);
      if (!right || !source) throw new Error();
      const summary = element("summary", t("visualScore") + " " + match.score.toFixed(2));
      const link = element("button", source.title);
      link.className = "source-link";
      link.type = "button";
      link.onclick = () => jump(match.id, match);
      box.append(summary, link);
      compare(box, left, right, t);
    } catch {
      box.replaceChildren(element("summary", t("missingSource")));
    }
  }
}
