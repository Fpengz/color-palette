import en from "./en.json";
import zh from "./zh.json";

export const translations = { en, zh };
const browserLocale = navigator.language?.toLowerCase().startsWith("zh") ? "zh" : "en";
const localeFromUrl = new URLSearchParams(window.location.search).get("lang");
export let currentLocale = ["en", "zh"].includes(localeFromUrl)
  ? localeFromUrl
  : (() => {
      try {
        return ["en", "zh"].includes(localStorage.getItem("chromix-locale"))
          ? localStorage.getItem("chromix-locale")
          : browserLocale;
      } catch {
        return browserLocale;
      }
    })();

export function t(key) {
  return translations[currentLocale][key] ?? translations.en[key] ?? key;
}

export function setLocale(locale) {
  if (!translations[locale] || locale === currentLocale) return;
  currentLocale = locale;
  try {
    localStorage.setItem("chromix-locale", locale);
  } catch {
    // Continue without persistence when storage is unavailable.
  }
  const url = new URL(window.location.href);
  url.searchParams.set("lang", locale);
  window.history.replaceState({}, "", url);
  return true;
}

export function fillTemplate(template, params = {}) {
  return template.replace(/\{(\w+)\}/g, (match, name) => {
    const value = params[name];
    if (value === undefined || value === null) return match;
    return Array.isArray(value) ? value.join(t("listSeparator")) : String(value);
  });
}
