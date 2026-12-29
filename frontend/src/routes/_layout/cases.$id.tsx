import { createFileRoute } from "@tanstack/react-router"
import { t } from "i18next"

import { DocumentPage } from "@/features/document/DocumentPage"

export const Route = createFileRoute("/_layout/cases/$id")({
  component: CasePage,
  head: () => ({
    meta: [{ title: `${t("document:pageTitle")} - ${t("app.name")}` }],
  }),
})

function CasePage() {
  const { id } = Route.useParams()
  return <DocumentPage key={id} id={id} />
}
