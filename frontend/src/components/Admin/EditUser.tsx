import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { t } from "i18next"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { useTranslation } from "react-i18next"
import { z } from "zod"

import { type UserPublic, UsersService, type UserUpdate } from "@/client"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import useCustomToast from "@/hooks/useCustomToast"
import { emailField, fullNameField, passwordField } from "@/i18n/validation"
import { handleError } from "@/utils"
import RoleFields, {
  levelChosen,
  levelMissing,
  levelToSend,
  roleShape,
} from "./RoleFields"

const formSchema = z
  .object({
    email: emailField(),
    full_name: fullNameField().optional(),
    password: passwordField().optional().or(z.literal("")),
    confirm_password: z.string().optional(),
    ...roleShape,
    is_active: z.boolean().optional(),
  })
  .refine((data) => !data.password || data.password === data.confirm_password, {
    error: () => t("validation.mismatch"),
    path: ["confirm_password"],
  })
  .refine(levelChosen, levelMissing)

type FormData = z.infer<typeof formSchema>

interface EditUserProps {
  user: UserPublic
  opener: HTMLElement | null
}

// Mounted by the page when asked for, so it starts open
const EditUser = ({ user, opener }: EditUserProps) => {
  const { t } = useTranslation("admin")
  const [isOpen, setIsOpen] = useState(true)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    criteriaMode: "all",
    defaultValues: {
      email: user.email,
      // Not undefined: a name typed and erased is then no change
      full_name: user.full_name ?? "",
      role: user.role,
      approval_level: user.approval_level?.toString() as "1" | "2" | undefined,
      is_active: user.is_active,
    },
  })

  // Read while rendering, or the form does not keep track of it
  const { dirtyFields } = form.formState

  const mutation = useMutation({
    mutationFn: (data: UserUpdate) =>
      UsersService.updateUser({ path: { user_id: user.id }, body: data }),
    // Sent now or failed now: never kept to be sent later
    networkMode: "always",
    onSuccess: () => {
      showSuccessToast(t("updated"))
      setIsOpen(false)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["users"] })
    },
  })

  const onSubmit = (data: FormData) => {
    const { email, full_name, password, role, is_active } = data
    // Only what was changed here is sent: a dialog left open must not undo what
    // someone else changed meanwhile
    mutation.mutate({
      ...(dirtyFields.email && { email }),
      ...(dirtyFields.full_name && { full_name }),
      ...(password && { password }),
      ...(dirtyFields.is_active && { is_active }),
      ...(dirtyFields.role && { role }),
      ...((dirtyFields.role || dirtyFields.approval_level) && {
        approval_level: levelToSend(data),
      }),
    })
  }

  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DialogContent
        className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-md"
        showCloseButton={false}
        onCloseAutoFocus={() => opener?.focus()}
      >
        <Form {...form}>
          <form noValidate onSubmit={form.handleSubmit(onSubmit)}>
            <DialogHeader>
              <DialogTitle>{t("editUser")}</DialogTitle>
              <DialogDescription>{t("editDescription")}</DialogDescription>
            </DialogHeader>
            <div className="grid gap-4 py-4">
              <FormField
                control={form.control}
                name="email"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>
                      {t("common:form.email")}{" "}
                      <span className="text-destructive">*</span>
                    </FormLabel>
                    <FormControl>
                      <Input
                        placeholder={t("common:form.email")}
                        type="email"
                        {...field}
                        required
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="full_name"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>{t("common:form.fullName")}</FormLabel>
                    <FormControl>
                      <Input
                        placeholder={t("common:form.fullName")}
                        type="text"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="password"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>{t("setPassword")}</FormLabel>
                    <FormControl>
                      <Input
                        placeholder={t("common:form.password")}
                        type="password"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="confirm_password"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>{t("common:form.confirmPassword")}</FormLabel>
                    <FormControl>
                      <Input
                        placeholder={t("common:form.confirmPassword")}
                        type="password"
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />

              <RoleFields />

              <FormField
                control={form.control}
                name="is_active"
                render={({ field }) => (
                  <FormItem className="flex items-center gap-3 space-y-0">
                    <FormControl>
                      <Checkbox
                        checked={field.value}
                        onCheckedChange={field.onChange}
                      />
                    </FormControl>
                    <FormLabel className="font-normal">
                      {t("isActive")}
                    </FormLabel>
                  </FormItem>
                )}
              />
            </div>

            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline" disabled={mutation.isPending}>
                  {t("common:button.cancel")}
                </Button>
              </DialogClose>
              <LoadingButton
                type="submit"
                loading={mutation.isPending}
                // Not the second click of a double click: the button may not
                // be disabled yet, or be enabled again
                onClick={(event) => {
                  if (event.detail > 1) event.preventDefault()
                }}
              >
                {t("common:button.save")}
              </LoadingButton>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}

export default EditUser
