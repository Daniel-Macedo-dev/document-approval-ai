import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { t } from "i18next"
import { Suspense, useCallback, useState } from "react"
import { useTranslation } from "react-i18next"

import { type UserPublic, UsersService } from "@/client"
import AddUser from "@/components/Admin/AddUser"
import { type UserTableData, useColumns } from "@/components/Admin/columns"
import DeleteUser from "@/components/Admin/DeleteUser"
import EditUser from "@/components/Admin/EditUser"
import type { UserRequest } from "@/components/Admin/UserActionsMenu"
import { DataTable } from "@/components/Common/DataTable"
import PendingUsers from "@/components/Pending/PendingUsers"
import useAuth from "@/hooks/useAuth"

function getUsersQueryOptions() {
  return {
    queryFn: async () =>
      (await UsersService.readUsers({ query: { skip: 0, limit: 100 } })).data,
    queryKey: ["users"],
  }
}

export const Route = createFileRoute("/_layout/admin")({
  component: Admin,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (user.role !== "administrator") {
      throw redirect({
        to: "/",
      })
    }
  },
  head: () => ({
    meta: [{ title: `${t("admin:pageTitle")} - ${t("app.name")}` }],
  }),
})

type OnRequest = (request: UserRequest) => void

function UsersTableContent({ onRequest }: { onRequest: OnRequest }) {
  const columns = useColumns(onRequest)
  const { user: currentUser } = useAuth()
  const { data: users } = useSuspenseQuery(getUsersQueryOptions())

  const tableData: UserTableData[] = users.data.map((user: UserPublic) => ({
    ...user,
    isCurrentUser: currentUser?.id === user.id,
  }))

  return <DataTable columns={columns} data={tableData} />
}

function UsersTable({ onRequest }: { onRequest: OnRequest }) {
  return (
    <Suspense fallback={<PendingUsers />}>
      <UsersTableContent onRequest={onRequest} />
    </Suspense>
  )
}

function Admin() {
  const { t } = useTranslation("admin")
  // The open dialog lives here, outside the table, with the user it was opened
  // for: the list may move or drop that row meanwhile. Each request has its own
  // key, so that the next dialog starts afresh
  const [request, setRequest] = useState<UserRequest & { key: number }>()
  const onRequest = useCallback<OnRequest>((next) => {
    setRequest((last) => ({ ...next, key: (last?.key ?? 0) + 1 }))
  }, [])
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{t("title")}</h1>
          <p className="text-sm text-muted-foreground">{t("subtitle")}</p>
        </div>
        <AddUser />
      </div>
      <UsersTable onRequest={onRequest} />
      {request?.action === "edit" && (
        <EditUser
          key={request.key}
          user={request.user}
          opener={request.opener}
        />
      )}
      {request?.action === "delete" && (
        <DeleteUser
          key={request.key}
          id={request.user.id}
          opener={request.opener}
        />
      )}
    </div>
  )
}
