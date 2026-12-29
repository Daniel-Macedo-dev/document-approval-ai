import { EllipsisVertical, Pencil, Trash2 } from "lucide-react"
import { useRef } from "react"
import { useTranslation } from "react-i18next"

import type { UserPublic } from "@/client"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import useAuth from "@/hooks/useAuth"

// What a row asks the page to open. The row may leave the table while the dialog
// is open, so the dialog cannot live in it
export interface UserRequest {
  action: "edit" | "delete"
  user: UserPublic
  // Gets the focus back when the dialog closes
  opener: HTMLElement | null
}

interface UserActionsMenuProps {
  user: UserPublic
  onRequest: (request: UserRequest) => void
}

export const UserActionsMenu = ({ user, onRequest }: UserActionsMenuProps) => {
  const { t } = useTranslation("admin")
  const trigger = useRef<HTMLButtonElement>(null)
  const { user: currentUser } = useAuth()

  if (user.id === currentUser?.id) {
    return null
  }

  const ask = (action: UserRequest["action"]) =>
    onRequest({ action, user, opener: trigger.current })

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          ref={trigger}
          variant="ghost"
          size="icon-sm"
          className="relative after:absolute after:-inset-1.5"
          aria-label={t("rowActions", { email: user.email })}
        >
          <EllipsisVertical />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => ask("edit")}>
          <Pencil />
          {t("editUser")}
        </DropdownMenuItem>
        <DropdownMenuItem variant="destructive" onSelect={() => ask("delete")}>
          <Trash2 />
          {t("deleteUser")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
