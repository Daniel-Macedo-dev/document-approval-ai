import { Eye, EyeOff } from "lucide-react"
import { useState } from "react"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"

// The password input of the kit has fixed English labels, so it cannot be used
export function PasswordField({
  className,
  ...props
}: React.ComponentProps<"input">) {
  const { t } = useTranslation()
  const [shown, setShown] = useState(false)
  const Icon = shown ? EyeOff : Eye

  return (
    <div className="relative">
      <Input
        {...props}
        type={shown ? "text" : "password"}
        className={cn("pr-10", className)}
      />
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="absolute top-0 right-0 text-muted-foreground after:absolute after:-inset-1"
        onClick={() => setShown(!shown)}
        aria-label={shown ? t("form.hidePassword") : t("form.showPassword")}
      >
        <Icon />
      </Button>
    </div>
  )
}
