import type { Page } from "@playwright/test"

import type { HistoryEntry } from "../../src/client"

// Fixed answers of GET /cases/{id}/history. Every name is invented.

const line = (
  at: string,
  event: HistoryEntry["event"],
  changes: Partial<HistoryEntry>,
): HistoryEntry => ({
  at,
  event,
  person: null,
  actor: "person",
  from: null,
  to: null,
  action: null,
  reason: null,
  ...changes,
})

const longReason = `O total cobrado passa do pedido de compra, e o fornecedor ainda não enviou o aditivo que explicaria a diferença. Peço a nota corrigida ou o aditivo aprovado, com a referência FICT${"0123456789".repeat(8)}.`

// Every kind of line, and every kind of author. Oldest first
export const history: HistoryEntry[] = [
  line("2026-11-21T13:00:00Z", "received", {
    person: "Ana Exemplo",
    to: "received",
  }),
  line("2026-11-21T13:00:09Z", "status_changed", {
    actor: "platform",
    from: "checking",
    to: "waiting_review",
  }),
  line("2026-11-21T14:00:00Z", "status_changed", {
    actor: "unknown",
    from: "waiting_review",
    to: "checking",
  }),
  // New check results moved the case while Bruno was deciding
  line("2026-11-22T12:00:00Z", "status_changed", {
    person: "Bruno Modelo",
    from: "checking",
    to: "waiting_review",
  }),
  line("2026-11-22T12:00:01Z", "denied", {
    person: "Bruno Modelo",
    action: "pass_to_approver",
    reason: "data_changed",
  }),
  line("2026-11-22T12:30:00Z", "denied", { reason: "invented_code" }),
  line("2026-11-23T15:00:00Z", "decision", {
    person: "Bruno Modelo",
    action: "send_back",
    reason: longReason,
  }),
]

/** Serves the history of a case. Added after `serve`, it is the one that answers. */
export const serveHistory = (
  page: Page,
  id: string,
  entries: HistoryEntry[] = history,
) =>
  page.route(`**/api/v1/cases/${id}/history`, (route) =>
    route.fulfill({ json: entries }),
  )
