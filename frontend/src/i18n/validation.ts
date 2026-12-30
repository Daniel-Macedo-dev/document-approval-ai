import { t } from "i18next"
import { z } from "zod"

// Messages are functions, so they follow the language in use when a form is
// checked
// As long as the server takes an address (backend/app/models.py)
export const emailField = () =>
  z
    .email({ error: () => t("validation.email") })
    .max(255, { error: () => t("validation.maxLength", { max: 255 }) })

export const passwordField = () =>
  z
    .string()
    .min(1, { error: () => t("validation.passwordRequired") })
    .min(8, { error: () => t("validation.passwordMin") })
    .max(128, { error: () => t("validation.passwordMax") })

// As long as the server takes a name (backend/app/models.py)
export const fullNameField = () =>
  z.string().max(255, { error: () => t("validation.maxLength", { max: 255 }) })

export const confirmField = () =>
  z.string().min(1, { error: () => t("validation.confirmRequired") })

// Why a document is sent back, rejected or passed on: spaces are no reason
export const reasonField = () =>
  z
    .string()
    .trim()
    .min(1, { error: () => t("validation.reasonRequired") })
