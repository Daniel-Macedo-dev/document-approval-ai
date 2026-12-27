import { useTranslation } from "react-i18next"

// The shared words by their code names. Each key is written out so that lint
// sees it.
export function useWords() {
  const { t } = useTranslation()
  return {
    status: {
      received: t("status.received"),
      reading: t("status.reading"),
      checking: t("status.checking"),
      waiting_review: t("status.waiting_review"),
      waiting_approval: t("status.waiting_approval"),
      approved: t("status.approved"),
      rejected: t("status.rejected"),
      sent_back: t("status.sent_back"),
      posting: t("status.posting"),
      posted: t("status.posted"),
    },
    role: {
      sender: t("role.sender"),
      reviewer: t("role.reviewer"),
      approver: t("role.approver"),
      administrator: t("role.administrator"),
    },
    action: {
      submit: t("action.submit"),
      approve: t("action.approve"),
      reject: t("action.reject"),
      send_back: t("action.send_back"),
      pass_to_approver: t("action.pass_to_approver"),
    },
    result: {
      pass: t("result.pass"),
      fail: t("result.fail"),
      cannot_check: t("result.cannot_check"),
    },
    field: {
      found: t("field.found"),
      missing: t("field.missing"),
      unclear: t("field.unclear"),
    },
    documentType: {
      invoice: t("documentType.invoice"),
      contract: t("documentType.contract"),
      amendment: t("documentType.amendment"),
      delivery_sheet: t("documentType.delivery_sheet"),
    },
  }
}

export type Status = keyof ReturnType<typeof useWords>["status"]
export type CheckResult = keyof ReturnType<typeof useWords>["result"]
