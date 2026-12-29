import i18n from "i18next"
import { initReactI18next } from "react-i18next"

import enAdmin from "./locales/en/admin.json"
import enCommon from "./locales/en/common.json"
import enHome from "./locales/en/home.json"
import enLogin from "./locales/en/login.json"
import enParts from "./locales/en/parts.json"
import enSettings from "./locales/en/settings.json"
import ptAdmin from "./locales/pt-BR/admin.json"
import ptCommon from "./locales/pt-BR/common.json"
import ptHome from "./locales/pt-BR/home.json"
import ptLogin from "./locales/pt-BR/login.json"
import ptParts from "./locales/pt-BR/parts.json"
import ptSettings from "./locales/pt-BR/settings.json"

const storageKey = "language"

i18n.on("languageChanged", (language) => {
  localStorage.setItem(storageKey, language)
  document.documentElement.lang = language
})

i18n.use(initReactI18next).init({
  resources: {
    "pt-BR": {
      admin: ptAdmin,
      common: ptCommon,
      home: ptHome,
      login: ptLogin,
      parts: ptParts,
      settings: ptSettings,
    },
    en: {
      admin: enAdmin,
      common: enCommon,
      home: enHome,
      login: enLogin,
      parts: enParts,
      settings: enSettings,
    },
  },
  lng: localStorage.getItem(storageKey) ?? "pt-BR",
  // Lint keeps the two languages complete, so a gap is shown and never filled
  fallbackLng: false,
  parseMissingKeyHandler: (key) => `⟦${key}⟧`,
  defaultNS: "common",
  initAsync: false,
  interpolation: { escapeValue: false },
})

export default i18n
