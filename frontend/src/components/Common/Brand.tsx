import { useTranslation } from "react-i18next"

import { cn } from "@/lib/utils"

// `compact` leaves only the mark on narrow screens
export function Brand({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation()
  return (
    <span className="flex items-center gap-2 whitespace-nowrap text-sm font-semibold">
      <img src="/assets/images/favicon.svg" alt="" className="size-6" />
      <span className={cn(compact && "sr-only sm:not-sr-only")}>
        {t("app.name")}
      </span>
    </span>
  )
}
