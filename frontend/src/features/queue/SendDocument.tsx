import { useMutation } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { CircleAlert, Info, LoaderCircle, type LucideIcon } from "lucide-react"
import { type ReactNode, useRef, useState } from "react"
import { useDropzone } from "react-dropzone"
import { useTranslation } from "react-i18next"

import {
  DocumentsService,
  type DocumentType,
  type Refusal,
  type Body_documents_upload_document as Upload,
} from "@/client"
import { Button } from "@/components/ui/button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useWords } from "@/i18n/words"
import { cn } from "@/lib/utils"

// The one place where a sender gives a document, one file at a time
export function SendDocument({
  onSent,
  onSentInView,
}: {
  /** An upload ended well, also after the sender left the screen. */
  onSent: () => void
  /** The same, only while this is still on the screen. */
  onSentInView: () => void
}) {
  const { t } = useTranslation("home")
  const types = useWords().documentType
  const [type, setType] = useState<DocumentType>()
  // The files of the last drop that were not sent, and why
  const [untyped, setUntyped] = useState<string>()
  const [extra, setExtra] = useState<string>()
  const chooser = useRef<HTMLButtonElement>(null)

  const send = useMutation({
    mutationFn: async (body: Upload) =>
      (await DocumentsService.uploadDocument({ body, timeout: 60000 })).data,
    onSuccess: onSent,
    // With no network the request must fail, not wait in silence
    networkMode: "always",
  })
  // What is given to "mutate" does not run once the component is gone
  const inView = { onSuccess: onSentInView }
  const name = send.variables && (send.variables.file as File).name
  // A refusal has a code. Without one, the server did not answer as it should
  const answer = isAxiosError<Partial<Refusal>>(send.error)
    ? send.error.response
    : undefined
  const code = answer?.data?.code
  const silent = !answer || answer.status >= 500

  const onDrop = (files: File[]) => {
    const [first, ...others] = files
    if (!first) return
    const left = send.isPending ? files : others
    setExtra(left.map((file) => file.name).join(", ") || undefined)
    if (send.isPending) return
    setUntyped(type ? undefined : first.name)
    if (type) send.mutate({ file: first, type }, inView)
    else send.reset()
  }
  // It stays on while a file is on its way: a zone that is off would let the
  // browser open what is dropped on it
  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    onDrop,
    noClick: true,
    noKeyboard: true,
  })

  const again = () => {
    if (!send.variables || !type) return
    // The button goes away, so the focus must not go with it
    chooser.current?.focus()
    setExtra(undefined)
    send.mutate({ file: send.variables.file, type }, inView)
  }

  return (
    <div>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Select
          value={type ?? ""}
          onValueChange={(value) => {
            setType(value as DocumentType)
            setUntyped(undefined)
          }}
        >
          <SelectTrigger
            aria-label={t("upload.type")}
            className="w-full data-[size=default]:h-11 sm:w-56"
          >
            <SelectValue placeholder={t("upload.type")} />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(types).map(([value, word]) => (
              <SelectItem key={value} value={value}>
                {word}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <div
          {...getRootProps()}
          className={cn(
            "flex min-h-11 flex-1 items-center rounded-md border border-dashed border-input py-0.5 pr-1 pl-3 text-sm text-muted-foreground",
            isDragActive && "border-solid border-ring bg-accent",
          )}
        >
          <input {...getInputProps()} multiple={false} aria-hidden />
          {/* No gap on the line: the hidden input would take one too */}
          <span className="mr-auto">{t("upload.hint")}</span>
          <Button
            ref={chooser}
            type="button"
            variant="outline"
            className="ml-3 shrink-0 text-foreground aria-disabled:opacity-50"
            aria-disabled={send.isPending}
            onClick={() => {
              if (!send.isPending) open()
            }}
          >
            {t("upload.choose")}
          </Button>
        </div>
      </div>

      {/* Both regions are always there, so that what enters them is read */}
      <div role="status">
        {send.isPending && (
          <Message icon={LoaderCircle} spin>
            {t("upload.sending", { name })}
          </Message>
        )}
        {send.isSuccess && (
          <span className="sr-only">{t("upload.sent", { name })}</span>
        )}
        {extra && (
          <Message icon={Info}>
            {t("upload.oneAtATime", { name: extra })}
          </Message>
        )}
      </div>
      <div role="alert">
        {untyped && (
          <Message icon={CircleAlert}>
            {t("upload.needType", { name: untyped })}
          </Message>
        )}
        {send.isError && (
          <Message icon={CircleAlert}>
            {code
              ? t("upload.refused", {
                  name,
                  reason: t(`codes:refusal.${code}`),
                })
              : silent
                ? t("upload.noAnswer", { name })
                : t("upload.failed", { name })}
          </Message>
        )}
        {send.isError && !code && (
          <Button variant="outline" className="mt-2" onClick={again}>
            {t("upload.again")}
          </Button>
        )}
      </div>
    </div>
  )
}

function Message({
  icon: Icon,
  spin,
  children,
}: {
  icon: LucideIcon
  spin?: boolean
  children: ReactNode
}) {
  return (
    <p className="mt-2 flex items-start gap-2 text-sm font-medium">
      <Icon
        aria-hidden
        className={cn(
          "mt-0.5 size-4 shrink-0",
          spin && "motion-safe:animate-spin",
        )}
      />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </p>
  )
}
