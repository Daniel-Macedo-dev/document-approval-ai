import { useTranslation } from "react-i18next"

import type { Case, CaseCheck, CaseFinding } from "@/client"
import { formatDate } from "@/components/Common/DateText"
import { percent, reais, useFieldName } from "./values"

// The words of a reason; a code with no words yet names the rule instead
export function useReason() {
  const { t, i18n } = useTranslation("document")
  return (check: CaseCheck, finding: CaseFinding) => {
    const key = `codes:reason.${finding.reason}`
    if (i18n.exists(key)) return t(key)
    return t(check.result === "fail" ? "why.failed" : "why.unchecked", {
      rule: check.rule,
      name: t(`rule.${check.rule}`),
    })
  }
}

/** One sentence: why the document waits, or where its case is. */
export function Why({ data }: { data: Case }) {
  const { t, i18n } = useTranslation("document")
  const reason = useReason()
  const fieldName = useFieldName()
  const { status, run, checks, payable } = data
  const flagged = checks.find((check) => check.result !== "pass")
  const readFailed =
    run?.status === "model_error" || run?.status === "reading_error"
  const blocking =
    status === "waiting_review" && !readFailed ? flagged : undefined
  const finding = blocking?.findings[0]

  const sentence = () => {
    if (readFailed) return t(`why.${run.status}`)
    if (blocking && finding) {
      const { amount, percent: share } = finding.difference
      const how = [
        amount !== undefined && reais(String(amount)),
        share !== undefined && `(${percent(String(share))})`,
      ].filter(Boolean)
      const words = reason(blocking, finding)
      if (how.length) {
        return t("why.difference", { reason: words, how: how.join(" ") })
      }
      const missing = String(finding.found.missing ?? "")
      return i18n.exists(`fields:${missing}`)
        ? t("why.about", { reason: words, what: fieldName(missing) })
        : `${words}.`
    }
    if (status === "waiting_approval" && checks.length) {
      return t(flagged ? "why.flagged" : "why.passed")
    }
    if (status === "posted" && payable) {
      return t("why.paid", {
        amount: reais(payable.amount),
        date: formatDate(payable.payment_date, i18n.language),
      })
    }
    return t(`why.${status}`)
  }

  return (
    <div className="flex flex-col gap-2 [overflow-wrap:anywhere]">
      <p className="text-2xl leading-snug font-semibold text-balance tabular-nums">
        {sentence()}
      </p>
      {blocking && finding && (
        <p className="text-sm text-muted-foreground">
          {t("rule.cited", {
            rule: blocking.rule,
            name: t(`rule.${blocking.rule}`),
            code: finding.passage.policy_code,
            section: finding.passage.section,
          })}
        </p>
      )}
    </div>
  )
}
