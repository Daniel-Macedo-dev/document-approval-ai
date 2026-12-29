import { Link } from "@tanstack/react-router"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"

const ErrorComponent = () => {
  const { t } = useTranslation()
  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center gap-4 p-4 text-center"
      data-testid="error-component"
    >
      <h1 className="text-4xl font-semibold">{t("error.title")}</h1>
      <p className="text-muted-foreground">{t("error.description")}</p>
      <Button asChild>
        <Link to="/">{t("error.home")}</Link>
      </Button>
    </div>
  )
}

export default ErrorComponent
