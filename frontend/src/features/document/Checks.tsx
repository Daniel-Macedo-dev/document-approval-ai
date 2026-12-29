import { Link } from "@tanstack/react-router"
import { FileText } from "lucide-react"
import { useTranslation } from "react-i18next"

import type { CaseCheck, CaseFinding } from "@/client"
import { ResultMark } from "@/components/Common/ResultMark"
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion"
import { Button } from "@/components/ui/button"
import { useWords } from "@/i18n/words"
import { cn } from "@/lib/utils"
import { useLineFieldName, useMissingName, Value } from "./values"
import { useReason } from "./Why"

const trigger =
  "scroll-mt-14 gap-2 px-3 py-3 transition-colors focus-visible:-outline-offset-2! hover:bg-muted/50 hover:no-underline aria-[current=true]:bg-muted aria-[current=true]:font-semibold aria-[current=true]:shadow-[inset_3px_0_0_var(--primary)]"

function Finding({
  check,
  finding,
}: {
  check: CaseCheck
  finding: CaseFinding
}) {
  const { t, i18n } = useTranslation("document")
  const reason = useReason()
  const fieldName = useLineFieldName()
  const missingName = useMissingName()
  const words = useWords()
  const { passage, contract } = finding
  // What could not be checked has no difference, and says so with a dash
  const unknown =
    check.result === "cannot_check" || finding.found.missing !== undefined
  const sides = (["expected", "found", "difference"] as const).filter(
    (side) =>
      Object.keys(finding[side]).length || (unknown && side === "difference"),
  )

  const label = (key: string) =>
    i18n.exists(`document:key.${key}`) ? t(`key.${key}`) : fieldName(key)
  const shown = (key: string, value: string) => {
    // "missing" holds the name of what is not known, not a value
    if (key === "missing") return missingName(value) ?? t("missing.unknown")
    // An earlier case: a link with its number, not its identifier
    if (key === "case_id") {
      return (
        <Link
          to="/cases/$id"
          params={{ id: value }}
          className="font-semibold underline underline-offset-2"
        >
          {finding.found.number || t("common:notInformed")}
        </Link>
      )
    }
    // How K5 writes the end of a contract that states none
    if (key === "valid_until" && value === "None") {
      return t("common:notInformed")
    }
    // These keys hold a code of the server, not a text of the document
    if (["supplier", "order", "status"].includes(key)) {
      if (value in words.status) {
        return words.status[value as keyof typeof words.status]
      }
      if (i18n.exists(`document:value.${value}`)) return t(`value.${value}`)
    }
    return <Value name={key} value={value} />
  }

  return (
    <div className="flex flex-col gap-3">
      {finding.reason && (
        <p className="font-medium">{reason(check, finding)}</p>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        {sides.map((side) => (
          <div
            key={side}
            // Always the third column, also with nothing expected
            className={cn("min-w-0", side === "difference" && "sm:col-start-3")}
          >
            <h4 className="border-b pb-1 font-semibold sm:text-right">
              {t(`side.${side}`)}
            </h4>
            <dl>
              {Object.entries(finding[side])
                // The number of an earlier case is the text of its link
                .filter(
                  ([key]) => key !== "number" || !("case_id" in finding[side]),
                )
                .map(([key, value]) => (
                  <div
                    key={key}
                    className="flex justify-between gap-3 pt-1 text-right sm:block"
                  >
                    <dt className="text-left text-xs text-muted-foreground sm:text-right">
                      {label(key)}
                    </dt>
                    <dd className="min-w-0 tabular-nums [overflow-wrap:anywhere]">
                      {shown(key, String(value))}
                    </dd>
                  </div>
                ))}
            </dl>
            {!Object.keys(finding[side]).length && (
              <p className="pt-1 text-right">{t("side.none")}</p>
            )}
          </div>
        ))}
      </div>
      <figure className="flex flex-col gap-1">
        <blockquote className="border-l-2 pl-3">{passage.text}</blockquote>
        <figcaption className="pl-3.5 text-xs text-muted-foreground">
          {t("rule.cited", {
            rule: check.rule,
            name: t(`rule.${check.rule}`),
            code: passage.policy_code,
            section: passage.section,
          })}
        </figcaption>
      </figure>
      {contract && (
        <p className="text-muted-foreground">
          {[
            t("contract.number", { number: contract.number }),
            contract.amendment_number > 0 &&
              t("contract.amendment", { number: contract.amendment_number }),
            contract.clause &&
              t("contract.clause", { clause: contract.clause }),
            contract.page && t("contract.page", { page: contract.page }),
          ]
            .filter(Boolean)
            .join(", ")}
        </p>
      )}
    </div>
  )
}

export function Checks({
  checks,
  selected,
  onSelect,
  onShow,
}: {
  checks: CaseCheck[]
  selected?: string
  onSelect: (check: CaseCheck) => void
  /** Given where the paper is not in sight: opens it from the button `from`. */
  onShow?: (check: CaseCheck, from: HTMLElement) => void
}) {
  const { t } = useTranslation("document")
  const open = checks.filter((check) => check.result !== "pass")
  const passed = checks.filter((check) => check.result === "pass")

  const item = (check: CaseCheck) => (
    <AccordionItem key={check.rule} value={check.rule}>
      <AccordionTrigger
        className={trigger}
        aria-current={selected === check.rule || undefined}
        onClick={(event) => {
          const button = event.currentTarget
          // The first click only selects: it never closes what is open
          if (selected !== check.rule && button.dataset.state === "open") {
            event.preventDefault()
          }
          onSelect(check)
          button.scrollIntoView({ block: "nearest" })
        }}
      >
        <span className="flex flex-1 flex-wrap items-center gap-x-2 gap-y-1">
          <ResultMark result={check.result} />
          {t("rule.title", {
            rule: check.rule,
            name: t(`rule.${check.rule}`),
          })}
        </span>
      </AccordionTrigger>
      <AccordionContent className="flex flex-col gap-6 px-3 pt-3">
        {/* What failed first, as in the headline, then what is not known */}
        {[...check.findings]
          .sort(
            (a, b) =>
              Number(a.found.missing !== undefined) -
              Number(b.found.missing !== undefined),
          )
          .map((finding, index) => (
            <Finding key={index} check={check} finding={finding} />
          ))}
        {onShow && (
          <Button
            variant="outline"
            className="h-11 self-start"
            onClick={(event) => onShow(check, event.currentTarget)}
          >
            <FileText aria-hidden />
            {t("paper.open")}
          </Button>
        )}
      </AccordionContent>
    </AccordionItem>
  )

  if (!checks.length) {
    return <p className="text-sm text-muted-foreground">{t("checks.none")}</p>
  }
  return (
    <Accordion
      type="multiple"
      defaultValue={open.map((check) => check.rule)}
      className="border-t"
    >
      {open.map(item)}
      {passed.length > 0 && (
        <AccordionItem value="passed">
          <AccordionTrigger className={trigger}>
            {t("checks.passed", { count: passed.length })}
          </AccordionTrigger>
          <AccordionContent className="border-t pl-3">
            <Accordion type="multiple">{passed.map(item)}</Accordion>
          </AccordionContent>
        </AccordionItem>
      )}
    </Accordion>
  )
}
