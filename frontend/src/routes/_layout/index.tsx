import { createFileRoute } from "@tanstack/react-router"
import { t } from "i18next"

import { QueuePage } from "@/features/queue/QueuePage"

export const Route = createFileRoute("/_layout/")({
  component: QueuePage,
  head: () => ({
    meta: [{ title: `${t("home:pageTitle")} - ${t("app.name")}` }],
  }),
})
