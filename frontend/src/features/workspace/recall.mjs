// Search only saved evidence. Never index drafts, model settings, or earlier citations.
const categories = {
  viewer: /\b(?:photos?|pictures?|images?|palettes?|swatches|swatch|colou?rs?)\b|图片|照片|色板|配色|颜色|主色/i,
  formula: /\b(?:recipes?|mix(?:es|ing)?|formulas?|formulations?|ingredients?)\b|配方|用量|组分/i,
  compare: /\b(?:trials?|results?|measurements?|lab|delta\s*e(?:00)?)\b|ΔE|色差|试验|试样|实测|打样|实验/i,
  emission: /\b(?:spectrum|spectra|emission|wavelength|peak)\b|光谱|波长|峰值/i,
};
const ignored = new Set(("a an the for with from using use what which was is were are my in as it to i me do " +
  "we you our about did can could that this those have has of on and or at please any show pull up find " +
  "remember recall search look get tell give bring open previous earlier past prior old last recent latest " +
  "again before same similar related matching saved first second third chat chats conversation conversations " +
  "session sessions how much many had make made used generate create kg grams png jpg jpeg webp csv " +
  "confirmed recorded discuss discussed history yesterday formerly retrieve back ever there " +
  "outcome outcomes compare check improve explain analyze analyse adapt why should would change help extract data notes note resin material materials batch new scale reuse").split(" "));

function terms(text) {
  const latin = text.toLowerCase().replace(/#[\da-f]{6}/g, "").match(/[a-z][a-z0-9]+/g) || [];
  const words = latin.filter(word => !ignored.has(word) && !Object.values(categories).some(re => re.test(word)));
  const chinese = text.replace(/之前|以前|上次|先前|最近|上一个|历史|记得|查找|搜索|帮我|过去|聊天|对话|记录|显示|回忆|找出|那个|我们|什么|结果|材料|原来|试样|已确认|使用|生成|调配|配制|公斤|千克|配方|试验|打样|色板|图片|颜色|照片|实测|色差|光谱|看看|给我/g, " ");
  for (const phrase of chinese.match(/[\u3400-\u9fff]+/g) || []) {
    for (let i = 0; i < phrase.length - 1; i++) words.push(phrase.slice(i, i + 2));
  }
  return new Set(words);
}

export function recallIntent(text) {
  const historical = /\b(?:recall|remember|previous|prior|earlier|past|last|history|yesterday|before|saved|old|again|recent|latest|formerly|did we|did I|we used|we made)\b|以前|之前|上次|历史|昨天|记得|曾经|过去|先前|最近|原来|回忆|上一个/i.test(text);
  const lookup = /\b(?:find|search|look up|retrieve|pull up|bring back|show (?:me|my|our|the)|what was|which chat)\b|搜索|查找|找出|翻出|找一下|查看.*记录/i.test(text);
  const wants = Object.keys(categories).filter(key => categories[key].test(text));
  const reuse = /^(?:please )?(?:use|mix)\b|\b(?:reuse|make|scale|create|generate)\b|\bmix\s+\d|沿用|重新|使用|生成|配制|调配/i.test(text);
  const analyze = /\b(?:why|improve|explain|analy[sz]e|adapt|recommend|suggest|should)\b|为什么|改进|分析|建议|优化/i.test(text);
  return { historical, lookup, wants, reuse, analyze };
}

function labValues(text) {
  const match = text.match(/(?:target|目标色?|lab)\s*[·:(：\[]*\s*(\d+(?:\.\d+)?)\s*[,， ]\s*([-+\d.]+)\s*[,， ]\s*([-+\d.]+)/i);
  return match?.slice(1).map(Number);
}

export function indexConversation(data) {
  const entries = [];
  let prompt = "";
  let fileName = "";
  let cited = false;
  for (const [position, row] of data.log.entries()) {
    if (row.kind === "message" && row.operator) {
      cited = false;
      prompt = row.text;
      fileName = "";
      continue;
    }
    if (row.kind === "sources") cited = true;
    if (!cited && !row.skipRecall && row.kind === "message" && !row.upload && !row.operator) {
      entries.push({ position, type: "message", prompt, text: row.text.slice(0, 750) });
    }
    if (row.kind === "tool" && row.name === "compare_previous" && !row.result.status) {
      entries.push({ position, type: "compare", prompt, text: "ΔE00 " + row.result.before + " → " + row.result.after });
    }
    if (row.kind !== "card") continue;
    const type = row.key === "extractedPalette" ? "viewer" : row.key;
    if (!Object.hasOwn(categories, type)) continue;
    if (row.file) fileName = row.file.name || "";
    const colors = row.colors?.map(([hex]) => hex) || [];
    const ingredients = row.recipe?.rows.map(item => item.name + " " + item.mass_kg + " kg");
    const text = [row.vision?.caption, row.text, row.spectrum?.slice(0, 300), ingredients?.join(", ")].filter(Boolean).join("\n");
    const measured = text.match(/(?:measured|实测色?)\s*·\s*([-+\d., ]+)/i);
    entries.push({
      position, type, prompt, text, colors, fileName, image: !!row.file,
      measured: row.readings?.measured || measured?.[1].split(",").map(Number),
      digital: type === "compare" && !!colors.length,
      lab: row.readings?.target || (type === "compare" ? labValues(text) : undefined),
    });
  }
  if (data.readings && data.labReport && !entries.some(entry => sameReading(entry, data.readings))) {
    entries.push({
      type: "compare", position: -1, lab: data.readings.target, measured: data.readings.measured,
      text: data.readings.target.join(", ") + " → " + data.readings.measured.join(", ") +
        " · ΔE00 " + data.labReport.delta_e_00.toFixed(3),
    });
  }
  return entries;
}

export function sameReading(entry, sample) {
  return entry.measured?.length === 3 && entry.lab?.length === 3 &&
    entry.measured.every((v, i) => Math.abs(v - sample.measured[i]) < 0.00051 &&
      Math.abs(entry.lab[i] - sample.target[i]) < 0.00051);
}

function channelDistance(a, b) {
  const channel = (hex, i) => parseInt(hex.slice(i, i + 2), 16);
  return Math.hypot(...[1, 3, 5].map(i => channel(a, i) - channel(b, i)));
}

// RGB proximity ranks search hits only. It is not a perceptual match or tolerance.
export function searchContext(chats, text, context = {}) {
  const { historical, lookup, wants } = recallIntent(text);
  const explicit = context.direct ?? (historical || lookup);
  const words = terms(text);
  const hexes = text.match(/#[a-f\d]{6}/ig) || context.colors || [];
  const lab = labValues(text) || context.lab;
  const results = [];
  for (const chat of chats) {
    if (chat.id === context.exclude) continue;
    const candidates = [];
    for (const row of chat.entries) {
      const corpus = [chat.title, row.prompt, row.fileName, row.text].join(" ");
      const indexed = terms(corpus);
      const hits = [...words].filter(word => indexed.has(word)).length;
      const type = wants.includes(row.type);
      if (explicit && wants.length && !type && !(row.image && wants.includes("formula"))) continue;
      if (row.digital && /trials?|实测|试验|打样/i.test(text)) continue;
      let similarity = 0;
      for (const color of row.colors || []) {
        for (const hex of hexes) {
          const distance = channelDistance(hex, color);
          if (distance <= 24) similarity = Math.max(similarity, 10 - distance / 4);
        }
      }
      if (lab && row.lab) {
        const distance = Math.hypot(...lab.map((component, i) => component - row.lab[i]));
        if (distance <= 3) similarity = Math.max(similarity, 10 - distance);
      }
      const named = (!hexes.length || context.colors) && !lab && hits > 0 &&
        (words.size < 4 || hits >= 2 || type);
      const browse = explicit && (type || !wants.length) && !words.size && !hexes.length && !lab;
      if (!similarity && !named && !browse) continue;
      if (!explicit && !similarity && !type && hits < 2 &&
          ![...words].some(word => indexed.has(word) && (word.length >= 4 || /[\u3400-\u9fff]/.test(word)))) continue;
      const score = hits * 4 + (row.image ? 1 : 0) + similarity + (type ? 6 : 0) + (row.confirmed ? 2 : 0);
      candidates.push({ ...row, score });
    }
    candidates.sort((a, b) => b.score - a.score || b.position - a.position);
    if (!candidates.length) continue;
    const best = candidates.find(row => !explicit || !wants.length || wants.includes(row.type));
    if (!best) continue;
    const items = [best];
    for (const key of wants) {
      const item = candidates.find(row => row.type === key);
      if (item && item !== best) items.push(item);
    }
    if (best.type === "formula" && !items.some(row => row.type === "viewer")) {
      const photo = chat.entries.findLast(row => row.image && row.position < best.position &&
        row.prompt === best.prompt && row.colors.includes(best.colors[0]));
      if (photo) items.push(photo);
    }
    results.push({ id: chat.id, title: chat.title, updated: chat.updated,
      score: best.score, items });
  }
  return results.sort((a, b) => b.score - a.score || b.updated - a.updated).slice(0, 3);
}

export function recallForModel(matches) {
  return matches.map(({ title, items }) => ({
    title: title.slice(0, 90),
    evidence: items.map(({ type, colors, text, fileName, confirmed, prompt, digital }) => ({
      type, colors, fileName, confirmed, digital,
      question: prompt?.slice(0, 160), result: text.slice(0, 440),
    })),
  }));
}

export function mayShare(provider, share) {
  return share === true || ["ollama", "lmstudio"].includes(provider);
}

// Keep current inputs intact and drop whole citations if the request budget is full.
export function modelWorkspace(attached, matches, provider, share) {
  if (mayShare(provider, share)) {
    const previousChats = recallForModel(matches);
    while (previousChats.length) {
      const payload = JSON.stringify({ ...attached, previousChats });
      if (payload.length <= 3000) return payload;
      if (previousChats.length === 1 && previousChats[0].evidence.length > 1) {
        previousChats[0].evidence.pop();
      } else previousChats.pop();
    }
  }
  return JSON.stringify(attached).slice(0, 3000);
}

export function references(matches) {
  return matches.map(({ id, items }) => ({
    id, items: items.map(({ position, trialId }) => ({ position, trialId })),
  }));
}
