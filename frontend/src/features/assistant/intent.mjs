// Read a request without a model. Only operator-supplied numbers are used.
export function parseRequest(text) {
  const hex = text.match(/#[\da-f]{6}(?![\da-f])/ig) || [];
  const masses = [...text.replace(/#[a-f0-9]+/ig, "").matchAll(/(?<![\d.,])([+-]?(?:\d*\.)?\d+)\s*(kg\b|kilograms?\b|公斤|千克|克|g\b|grams?\b)/ig)];
  const mass = masses[0];
  const kg = mass ? Number(mass[1]) / (/^(g|克)/i.test(mass[2]) ? 1000 : 1) : undefined;
  const numbers = text.replace(/(?:Δ|delta\s*)E\s*0{0,2}\b|CIEDE2000/ig, "")
    .match(/[+-]?(?:\d*\.)?\d+/g)?.map(Number) || [];
  const lines = text.replace(/，/g, ",").trim().split(/\r?\n/);
  if (lines.length > 2 && !/^(?:\d|nm|wavelength|波长)/i.test(lines[0])) lines.shift();
  const csv = lines.length > 1 && /^\d{3}\s*[,;\s]/.test(lines.at(-1)) ? lines.join("\n") : "";
  const plan = /plan (?:a |the )?(?:next )?trial|trial checklist|试验计划|规划试验|试验清单/i.test(text);
  let skill;
  if (csv || /(?:show|plot|analy[sz]e|find|graph|peak).*(?:spectrum|emission|wavelength|spectral)|光谱|峰值波长/i.test(text)) {
    skill = "emission";
  } else if (hex.length === 2 || plan || numbers.length === 6 && !mass || /compare|delta\s*e(?:00)?\b|ΔE|色差|对比|比较|\bLab\b.*\d/i.test(text)) {
    skill = "compare";
  } else if (kg !== undefined || /(?:mix|formulate|recipe|formula|formulation)\b|配方|混合|配制/i.test(text)) {
    skill = "formula";
  } else if (/palette|swatch|(?:dominant|frequent|common|main|extract).*(?:colou?r|hue)|(?:analy[sz]e|inspect|sample).*(?:photo|image|picture)|色板|主色|提取.*色|分析.*图/i.test(text)) {
    skill = "viewer";
  } else if (/what do you remember|show (?:my )?(?:memory|notes)|查看记忆|记得什么/i.test(text)) {
    skill = "memory";
  }
  const invalidMass = masses.length > 1 || /[\d.]\s*(?:lb[s]?|pounds?|tonnes?|tons?|mg|毫克|吨)\b/i.test(text);
  const invalidHex = (text.replace(/(?:swatch|colou?r)\s*#[1-9]\b/ig, "").match(/#/g) || []).length !== hex.length;
  if (!hex.length && !csv && !mass && numbers.length < 6 &&
      /^(?:what is|explain|how does|why|什么是|解释|为什么)/i.test(text)) skill = undefined;
  return { skill, hex, kg, numbers, csv, plan, invalidMass, invalidHex };
}

// Build a bounded sequence for a request the rules understand completely.
export function planSteps(text, request, fileName) {
  const steps = new Set();
  const wantsMix = /\b(?:mix|formulate|recipe|formula|formulation|mixing)\b|配方|配制|调配/i.test(text)
    || request.kg !== undefined;
  const image = /photo|image|picture|palette|swatch|extract.*colou?r|图片|照片|色板|提取.*色/i.test(text);
  const check = /compare|ΔE|delta\s*e|check.*match|色差|对比|比较/i.test(text);
  const sample = /\.(csv|txt)$/i.test(fileName || "");
  if (fileName) steps.add(sample ? "emission" : "viewer");
  if (request.skill) steps.add(request.skill);
  if (request.skill || fileName) {
    if (wantsMix && !request.csv) steps.add("formula");
    if (image && (steps.has("formula") || check)) steps.add("viewer");
    if (/show (?:my )?(?:memory|notes)|查看记忆/i.test(text)) steps.add("memory");
    if (check || request.plan) steps.add("compare");
    if (request.previous) steps.add("progressStep");
    if (request.plan) steps.add("trialStep");
  }
  // A recipe comparison consumes its prediction. Explicit pairs stand alone.
  const pair = request.hex.length === 2 || request.numbers.length === 6 && !request.hex.length;
  const order = pair && /(?:compare|比较|对比).*(?:then|然后|再).*(?:mix|recipe|配方)/i.test(text)
    ? ["compare", "formula"] : ["formula", "compare"];
  return ["memory", "viewer", "emission", ...order, "progressStep", "trialStep"]
    .filter(step => steps.has(step));
}

const vocabulary = new RegExp([
  // Values already read by parseRequest and swatchIndex.
  "#[\\da-f]{6}(?![\\da-f])", "(?:Δ|delta\\s*)E\\s*0{0,2}(?!\\w)", "[+-]?(?:\\d*\\.)?\\d+",
  "(?:swatch|colou?r)\\s*#?\\s*[1-9]\\b", "第[1-9一二三四五](?:个|种|色)",
  "\\b(?:first|second|third|fourth|fifth)\\b",
  // Words that cannot change what the request means.
  "\\b(?:kg|kilograms?|g|grams?|please|can|could|you|i|me|my|a|an|the|this|that|it|its|of|for|from|to|with|and|then|vs|versus|in|" +
  "mix|make|create|formulate|recipe|formula|formulation|batch|compare|check|difference|between|lab|target|sample|measured|" +
  "predicted|prediction|colou?rs?|swatch|palette|photo|image|picture|extract|show|plot|graph|spectrum|csv|notes?|memory|plan|next|trial|checklist)\\b",
  "公斤|千克|克|请|帮我|给我|我的|我|的|和|与|跟|及|并|再|然后|把|用|从|这张|这个|生成|配制|调配|配方|配|混合|对比|比较|色差|" +
  "目标|样品|实测|预测|颜色|色板|色块|照片|图片|提取|显示|查看|记忆|光谱|规划|试验|计划|清单|下一次|下次",
].join("|"), "giu");

// True only when every word is understood, so nothing the operator said is dropped.
export function isExplicit(text, request) {
  if (request.csv) return true;
  if (request.invalidMass || request.invalidHex) return false;
  if (/[^\s\p{P}\p{S}]/u.test(text.replace(vocabulary, " "))) return false;
  const mixes = request.skill === "formula" || /\b(?:mix|make|formula\w*|recipe)\b|配/i.test(text);
  if (request.hex.length > 2 || request.hex.length === 2 && mixes) return false;
  if (![0, 6].includes(request.numbers.length) && request.skill === "compare" && !request.hex.length && !mixes) return false;
  // "Sample … target …" gives the readings in the opposite order.
  return !/(?:sample|measured|样品|实测).*(?:target|目标)/is.test(text);
}

export function swatchIndex(text) {
  const number = text.match(/(?:swatch|colou?r)\s*#?\s*([1-9])\b(?!\s*(?:kg|g)\b)|第([1-9])(?:个|种)/i);
  if (number) return Number(number[1] || number[2]) - 1;
  const ordinal = text.match(/\b(first|second|third|fourth|fifth)\s+(?:(?:most common|dominant)\s+)?(?:colou?r|swatch)\b/i);
  if (ordinal) return ["first", "second", "third", "fourth", "fifth"].indexOf(ordinal[1].toLowerCase());
  const chinese = text.match(/第([一二三四五])(?:个|种|色)/);
  return chinese ? "一二三四五".indexOf(chinese[1]) : -1;
}
