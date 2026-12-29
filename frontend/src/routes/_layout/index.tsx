import { createFileRoute } from "@tanstack/react-router"
import { t } from "i18next"

import { QueuePage } from "@/features/queue/QueuePage"

export const Route = createFileRoute("/_layout/")({
  component: QueuePage,
  // The page of the queue, in the address. The first one is not written
  validateSearch: (search: Record<string, unknown>): { page?: number } => {
    const page = Number(search.page)
    // Not "{}": the raw value of the parent route would come through
    return { page: Number.isSafeInteger(page) && page > 1 ? page : undefined }
  },
  head: () => ({
    meta: [{ title: `${t("home:pageTitle")} - ${t("app.name")}` }],
  }),
})
