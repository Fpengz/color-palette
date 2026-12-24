export const $ = (selector) => document.querySelector(selector);

export function escapeHtml(text) {
  const element = document.createElement("div");
  element.textContent = text;
  return element.innerHTML;
}
