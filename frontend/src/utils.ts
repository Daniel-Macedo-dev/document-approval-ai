import { AxiosError } from "axios"
import { t } from "i18next"

// The API answers in English; the answers a screen can cause are translated
const serverMessages: Record<string, () => string> = {
  "Incorrect email or password": () => t("server.badLogin"),
  "Incorrect password": () => t("server.badPassword"),
  "Inactive user": () => t("server.inactive"),
  "New password cannot be the same as the current one": () =>
    t("server.samePassword"),
  "The user with this email already exists in the system.": () =>
    t("server.emailTaken"),
  "User with this email already exists": () => t("server.emailTaken"),
  "The user doesn't have enough privileges": () => t("server.noPermission"),
  "The user with this id does not exist in the system": () =>
    t("server.userNotFound"),
  "User not found": () => t("server.userNotFound"),
  "This user has history and cannot be deleted. Switch the account off.": () =>
    t("codes:refusal.has_history"),
}

function extractErrorMessage(err: Error): string {
  // The request may or may not have arrived, so nothing is said about that
  if (err instanceof AxiosError && !err.response) return t("server.noAnswer")
  const detail =
    err instanceof AxiosError ? (err.response?.data as any)?.detail : null
  return serverMessages[detail]?.() ?? t("server.unknown")
}

export const handleError = function (this: (msg: string) => void, err: Error) {
  const errorMessage = extractErrorMessage(err)
  this(errorMessage)
}

export const getInitials = (name: string): string => {
  return name
    .split(" ")
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase()
}
