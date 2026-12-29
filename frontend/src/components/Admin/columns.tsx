import type { ColumnDef } from "@tanstack/react-table"
import { CircleCheck, CircleOff } from "lucide-react"
import { useMemo } from "react"
import { useTranslation } from "react-i18next"

import type { UserPublic } from "@/client"
import type { DataTableFeatures } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { useWords } from "@/i18n/words"
import { cn } from "@/lib/utils"
import { UserActionsMenu, type UserRequest } from "./UserActionsMenu"

export type UserTableData = UserPublic & {
  isCurrentUser: boolean
}

function RoleBadge({ user }: { user: UserPublic }) {
  const { t } = useTranslation("admin")
  const role = useWords().role[user.role]

  return (
    <Badge variant={user.role === "administrator" ? "outline" : "secondary"}>
      {user.approval_level
        ? t("roleWithLevel", { role, level: user.approval_level })
        : role}
    </Badge>
  )
}

export function useColumns(
  onRequest: (request: UserRequest) => void,
): ColumnDef<DataTableFeatures, UserTableData>[] {
  const { t } = useTranslation("admin")

  // The table renders each `cell` as a component: a new function would mount the
  // cell again and lose what is open inside it
  return useMemo<ColumnDef<DataTableFeatures, UserTableData>[]>(
    () => [
      {
        accessorKey: "full_name",
        header: t("common:form.fullName"),
        cell: ({ row }) => {
          const fullName = row.original.full_name
          return (
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  "font-medium",
                  !fullName && "text-muted-foreground",
                )}
              >
                {fullName || t("common:notInformed")}
              </span>
              {row.original.isCurrentUser && (
                <Badge variant="outline">{t("you")}</Badge>
              )}
            </div>
          )
        },
      },
      {
        accessorKey: "email",
        header: t("common:form.email"),
        cell: ({ row }) => (
          <span className="text-muted-foreground">{row.original.email}</span>
        ),
      },
      {
        accessorKey: "role",
        header: t("role"),
        cell: ({ row }) => <RoleBadge user={row.original} />,
      },
      {
        accessorKey: "is_active",
        header: t("status"),
        cell: ({ row }) => {
          const active = row.original.is_active
          const Icon = active ? CircleCheck : CircleOff
          return (
            <div
              className={cn(
                "flex items-center gap-1.5",
                !active && "text-muted-foreground",
              )}
            >
              <Icon className="size-3.5" aria-hidden />
              {active ? t("active") : t("inactive")}
            </div>
          )
        },
      },
      {
        id: "actions",
        header: () => (
          <span className="sr-only">{t("common:table.actions")}</span>
        ),
        cell: ({ row }) => (
          <div className="flex justify-end">
            <UserActionsMenu user={row.original} onRequest={onRequest} />
          </div>
        ),
      },
    ],
    [t, onRequest],
  )
}
