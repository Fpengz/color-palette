import { t, currentLocale, translations, fillTemplate } from "../i18n/index.js";

export function responseError(data, fallback) {
  if (Array.isArray(data.detail)) return data.detail[0]?.msg || fallback;
  if (data.detail && typeof data.detail === "object") {
    // Prefer the localized template for the coded cause; the API message is
    // always English and is only the fallback.
    const key = `error_${data.detail.reason_code}`;
    const template = translations[currentLocale][key] ?? translations.en[key];
    if (template) return fillTemplate(template, data.detail.reason_params);
    return data.detail.message || fallback;
  }
  return data.detail || fallback;
}

// Inline tools share the same validation endpoints as the manual editors.
export async function toolPost(path, payload, signal, fallback) {
  const form = payload instanceof FormData;
  const response = await fetch(path, {
    method: "POST", signal,
    headers: form ? {} : { "Content-Type": "application/json" },
    body: form ? payload : JSON.stringify(payload),
  });
  const data = await response.json();
  signal.throwIfAborted();
  if (!response.ok) {
    throw new Error(Array.isArray(data.detail) ? t(fallback) : responseError(data, t(fallback)));
  }
  return data;
}
