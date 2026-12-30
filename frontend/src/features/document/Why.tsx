import { useTranslation } from "react-i18next"

import type { Case, CaseCheck, CaseFinding } from "@/client"
import { formatDate } from "@/components/Common/DateText"
import { decimal, percent, reais, useMissingName } from "./values"

// The words of a reason; a code with no words yet names the rule instead
export function useReason() {
  const { t, i18n } = useTranslation("document")
  return (check: CaseCheck, finding: CaseFinding) => {
    // Not a value read badly: only a price that cannot be kept comes with it
    if (
      finding.reason === "data_unclear" &&
      finding.found.unit_price !== undefined
    ) {
      return t("why.priceNotKept")
    }
    const key = `codes:reason.${finding.reason}`
    if (i18n.exists(key)) return t(key)
    // A part that could not be checked did not fail, even in a fail
    const failed =
      check.result === "fail" && finding.found.missing === undefined
    return t(failed ? "why.failed" : "why.unchecked", {
      rule: check.rule,
      name: t(`rule.${check.rule}`),
    })
  }
}

/** One sentence: why the document waits, or where its case is. */
export function Why({ data }: { data: Case }) {
  const { t, i18n } = useTranslation("document")
  const reason = useReason()
  const missingName = useMissingName()
  const { status, run, checks, payable } = data
  const flagged = checks.find((check) => check.result !== "pass")
  // Once a person has decided, the case no longer waits because of the reading
  const readFailed =
    status === "waiting_review" &&
    (run?.status === "model_error" || run?.status === "reading_error")
  const blocking =
    status === "waiting_review" && !readFailed ? flagged : undefined
  // On a fail, a part that could not be checked must not hide what failed
  const finding =
    (blocking?.result === "fail" &&
      blocking.findings.find(({ found }) => found.missing === undefined)) ||
    blocking?.findings[0]

  const sentence = () => {
    if (readFailed) return t(`why.${run.status}`)
    if (blocking && finding) {
      const { amount, percent: share, units } = finding.difference
      const how = [
        amount !== undefined && reais(String(amount)),
        share !== undefined && `(${percent(String(share))})`,
      ].filter(Boolean)
      const words = reason(blocking, finding)
      if (how.length) {
        return t("why.difference", { reason: words, how: how.join(" ") })
      }
      if (units !== undefined) {
        return t("why.units", {
          reason: words,
          // The number only picks the plural; the text shown is the decimal
          count: Number(units),
          units: decimal(String(units)),
        })
      }
      const { missing } = finding.found
      const what = missing && missingName(String(missing))
      return what ? t("why.about", { reason: words, what }) : `${words}.`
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
