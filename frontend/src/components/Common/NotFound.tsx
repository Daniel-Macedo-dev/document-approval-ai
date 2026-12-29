import { Link } from "@tanstack/react-router"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

const NotFound = () => {
  const { t } = useTranslation()
  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center gap-4 p-4 text-center"
      data-testid="not-found"
    >
      <h1 className="text-4xl font-semibold tabular-nums">404</h1>
      <p className="text-muted-foreground">{t("notFound.description")}</p>
      <Button asChild>
        <Link to="/">{t("notFound.home")}</Link>
      </Button>
    </div>
  )
}

export default NotFound
