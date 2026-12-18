/**
 * Internationalisation foundation (T017, B009).
 * Arabic is the default (RTL); English is secondary (LTR). The choice is persisted in the
 * browser until Phase 2 authentication syncs it to `accounts_user.preferred_language`.
 */
import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import ar from "./locales/ar/common.json";
import en from "./locales/en/common.json";

export const SUPPORTED_LANGUAGES = ["ar", "en"] as const;
export type AppLanguage = (typeof SUPPORTED_LANGUAGES)[number];
export const DEFAULT_LANGUAGE: AppLanguage = "ar";
export const LANGUAGE_STORAGE_KEY = "ftec.language";

export function isAppLanguage(value: unknown): value is AppLanguage {
  return typeof value === "string" && (SUPPORTED_LANGUAGES as readonly string[]).includes(value);
}

export function directionFor(language: AppLanguage): "rtl" | "ltr" {
  return language === "ar" ? "rtl" : "ltr";
}

function readStoredLanguage(): AppLanguage {
  try {
    const stored = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
    return isAppLanguage(stored) ? stored : DEFAULT_LANGUAGE;
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

function applyLanguage(language: string): void {
  const lang = isAppLanguage(language) ? language : DEFAULT_LANGUAGE;
  document.documentElement.lang = lang;
  document.documentElement.dir = directionFor(lang);
  // The browser tab title follows the interface language (it is fixed in index.html otherwise).
  document.title = i18n.getFixedT(lang)("appName");
  try {
    window.localStorage.setItem(LANGUAGE_STORAGE_KEY, lang);
  } catch {
    // Storage may be unavailable (private mode); the UI still works for this session.
  }
}

void i18n.use(initReactI18next).init({
  resources: { ar: { common: ar }, en: { common: en } },
  lng: readStoredLanguage(),
  fallbackLng: DEFAULT_LANGUAGE,
  supportedLngs: [...SUPPORTED_LANGUAGES],
  defaultNS: "common",
  ns: ["common"],
  interpolation: { escapeValue: false }, // React already escapes output
  initAsync: false,
});

applyLanguage(i18n.language);
i18n.on("languageChanged", applyLanguage);

export default i18n;
