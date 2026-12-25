// What the shop usually works with, most useful first. Kept in this browser with the settings.
export const shopFacts = ["resin", "process", "light", "instrument", "tolerance", "products"];

export function cleanShop(saved) {
  return Object.fromEntries(shopFacts
    .map(item => [item, typeof saved?.[item] === "string" ? saved[item].trim().slice(0, 80) : ""])
    .filter(([, value]) => value));
}

// Ask for one missing fact at a time, and never again for one the operator skipped.
export function nextFact(shop, skipped) {
  return shopFacts.find(item => !shop[item] && !skipped.includes(item));
}

// Ask only below a finished result, and never on top of another question.
export function mayAsk(rows) {
  const last = rows.at(-1);
  return rows.some(row => row.state === "stepDone") && !(last?.kind === "message" && /[?？]\s*$/.test(last.text));
}
