import i18n from "i18next"
import { initReactI18next } from "react-i18next"

import enAdmin from "./locales/en/admin.json"
import enCodes from "./locales/en/codes.json"
import enCommon from "./locales/en/common.json"
import enDocument from "./locales/en/document.json"
import enFields from "./locales/en/fields.json"
import enHistory from "./locales/en/history.json"
import enHome from "./locales/en/home.json"
import enLogin from "./locales/en/login.json"
import enParts from "./locales/en/parts.json"
import enSettings from "./locales/en/settings.json"
import ptAdmin from "./locales/pt-BR/admin.json"
import ptCodes from "./locales/pt-BR/codes.json"
import ptCommon from "./locales/pt-BR/common.json"
import ptDocument from "./locales/pt-BR/document.json"
import ptFields from "./locales/pt-BR/fields.json"
import ptHistory from "./locales/pt-BR/history.json"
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
      codes: ptCodes,
      common: ptCommon,
      document: ptDocument,
      fields: ptFields,
      history: ptHistory,
      home: ptHome,
      login: ptLogin,
      parts: ptParts,
      settings: ptSettings,
    },
    en: {
      admin: enAdmin,
      codes: enCodes,
      common: enCommon,
      document: enDocument,
      fields: enFields,
      history: enHistory,
      home: enHome,
      login: enLogin,
      parts: enParts,
      settings: enSettings,
    },
  },
  // Any other stored value may be another application's, and counts as none
  lng: localStorage.getItem(storageKey) === "en" ? "en" : "pt-BR",
  // Lint keeps the two languages complete, so a gap is shown and never filled
  fallbackLng: false,
  parseMissingKeyHandler: (key) => `⟦${key}⟧`,
  defaultNS: "common",
  initAsync: false,
  interpolation: { escapeValue: false },
})

export default i18n
