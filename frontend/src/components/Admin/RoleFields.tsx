import { t } from "i18next"
import { useFormContext, useWatch } from "react-hook-form"
import { useTranslation } from "react-i18next"
import { z } from "zod"

import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useWords } from "@/i18n/words"

// The role of a user and, for an approver only, the approval level
export const roleShape = {
  role: z.enum(["sender", "reviewer", "approver", "administrator"]),
  approval_level: z.enum(["1", "2"]).optional(),
}

type RoleValues = z.infer<z.ZodObject<typeof roleShape>>

export const levelChosen = (values: RoleValues) =>
  values.role !== "approver" || values.approval_level !== undefined

export const levelMissing = {
  error: () => t("admin:levelRequired"),
  path: ["approval_level"],
}

// What the API takes: a number for an approver, nothing for the other roles
export const levelToSend = ({ role, approval_level }: RoleValues) =>
  role === "approver" && approval_level
    ? (Number(approval_level) as 1 | 2)
    : null

const RoleFields = () => {
  const { t } = useTranslation("admin")
  const words = useWords()
  const { control } = useFormContext<RoleValues>()
  const role = useWatch({ control, name: "role" })

  return (
    <>
      <FormField
        control={control}
        name="role"
        render={({ field }) => (
          <FormItem>
            <FormLabel>{t("role")}</FormLabel>
            <Select value={field.value} onValueChange={field.onChange}>
              <FormControl>
                <SelectTrigger ref={field.ref} className="w-full">
                  <SelectValue />
                </SelectTrigger>
              </FormControl>
              <SelectContent>
                {Object.entries(words.role).map(([value, label]) => (
                  <SelectItem key={value} value={value}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FormMessage />
          </FormItem>
        )}
      />

      {role === "approver" && (
        <FormField
          control={control}
          name="approval_level"
          render={({ field }) => (
            <FormItem>
              <FormLabel>
                {t("level")} <span className="text-destructive">*</span>
              </FormLabel>
              <Select
                value={field.value ?? ""}
                onValueChange={field.onChange}
                required
              >
                <FormControl>
                  <SelectTrigger ref={field.ref} className="w-full">
                    <SelectValue placeholder={t("levelPlaceholder")} />
                  </SelectTrigger>
                </FormControl>
                <SelectContent>
                  <SelectItem value="1">
                    {t("levelOption", { level: 1 })}
                  </SelectItem>
                  <SelectItem value="2">
                    {t("levelOption", { level: 2 })}
                  </SelectItem>
                </SelectContent>
              </Select>
              <FormMessage />
            </FormItem>
          )}
        />
      )}
    </>
  )
}

export default RoleFields
