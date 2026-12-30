import type { ComponentProps } from "react"
import type { UseFormReturn } from "react-hook-form"
import { useTranslation } from "react-i18next"

import type { Action, Case } from "@/client"
import { Button } from "@/components/ui/button"
import {
  DialogClose,
  DialogContent,
  DialogFooter,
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
import { Textarea } from "@/components/ui/textarea"
import { useWords } from "@/i18n/words"

export type ReasonForm = { reason: string }

/** Asks why, before a decision that needs a reason. */
export function ReasonDialog({
  action,
  document: { type, number },
  form,
  onSend,
  ...content
}: ComponentProps<typeof DialogContent> & {
  action: Action
  document: Case["document"]
  form: UseFormReturn<ReasonForm>
  onSend: (values: ReasonForm) => void
}) {
  const { t } = useTranslation("document")
  const words = useWords()
  const name = words.action[action]
  return (
    <DialogContent
      {...content}
      showCloseButton={false}
      aria-describedby={undefined}
      className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-md"
    >
      <DialogTitle className="leading-snug [overflow-wrap:anywhere]">
        {t("decision.dialogTitle", {
          action: name,
          document: [words.documentType[type], number]
            .filter(Boolean)
            .join(" "),
        })}
      </DialogTitle>
      <Form {...form}>
        <form
          noValidate
          className="flex flex-col gap-4"
          onSubmit={form.handleSubmit(onSend)}
        >
          <FormField
            control={form.control}
            name="reason"
            render={({ field }) => (
              <FormItem>
                <FormLabel>{t("decision.reason")}</FormLabel>
                <FormControl>
                  <Textarea rows={4} required {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline" className="h-11">
                {t("common:button.cancel")}
              </Button>
            </DialogClose>
            <Button
              type="submit"
              className="h-11"
              // Not the second click of a double click
              onClick={(event) => {
                if (event.detail > 1) event.preventDefault()
              }}
            >
              {name}
            </Button>
          </DialogFooter>
        </form>
      </Form>
    </DialogContent>
  )
}
