import { useTranslation } from "react-i18next"

import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

const PendingUsers = () => {
  const { t } = useTranslation("admin")
  return (
    <Table className="md:[&_tbody_tr]:h-14">
      <TableHeader>
        <TableRow>
          <TableHead>{t("common:form.fullName")}</TableHead>
          <TableHead className="max-md:hidden">
            {t("common:form.email")}
          </TableHead>
          <TableHead>{t("role")}</TableHead>
          <TableHead className="max-md:hidden">{t("status")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {Array.from({ length: 5 }).map((_, index) => (
          <TableRow key={index}>
            <TableCell>
              <Skeleton className="h-4 w-32" />
            </TableCell>
            <TableCell className="max-md:hidden">
              <Skeleton className="h-4 w-40" />
            </TableCell>
            <TableCell>
              <Skeleton className="h-5 w-20 rounded-full" />
            </TableCell>
            <TableCell className="max-md:hidden">
              <Skeleton className="h-4 w-12" />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export default PendingUsers
