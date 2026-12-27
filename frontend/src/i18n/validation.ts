import { t } from "i18next"
import { z } from "zod"

// Messages are functions, so they follow the language in use when a form is
// checked
export const emailField = () => z.email({ error: () => t("validation.email") })

export const passwordField = () =>
  z
    .string()
    .min(1, { error: () => t("validation.passwordRequired") })
    .min(8, { error: () => t("validation.passwordMin") })
    .max(128, { error: () => t("validation.passwordMax") })

export const confirmField = () =>
  z.string().min(1, { error: () => t("validation.confirmRequired") })
