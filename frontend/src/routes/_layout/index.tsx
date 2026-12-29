import { createFileRoute } from "@tanstack/react-router"
import { t } from "i18next"
import { useTranslation } from "react-i18next"

import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/")({
  component: Home,
  head: () => ({
    meta: [{ title: `${t("home:pageTitle")} - ${t("app.name")}` }],
  }),
})

function Home() {
  const { t } = useTranslation("home")
  const { user: currentUser } = useAuth()

  return (
    <div>
      <h1 className="text-xl font-semibold break-words">
        {t("greeting", {
          name: currentUser?.full_name || currentUser?.email,
        })}
      </h1>
      <p className="text-sm text-muted-foreground">{t("welcome")}</p>
    </div>
  )
}
