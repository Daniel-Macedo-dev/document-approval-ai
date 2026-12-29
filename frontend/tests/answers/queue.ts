import type { Page } from "@playwright/test"

import type { CaseList, CaseRow, Reason } from "../../src/client"

// Fixed answers of GET /cases. Every name, number and amount is invented.

const id = (n: number) =>
  `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`

const failed = (...reasons: Reason[]): CaseRow["reasons"] =>
  reasons.map((reason) => ({ rule: "K7", reason }))

export const row = (n: number, changes: Partial<CaseRow> = {}): CaseRow => ({
  id: id(n),
  status: "approved",
  type: "invoice",
  number: String(800 + n).padStart(6, "0"),
  supplier_name: "Metalúrgica Fictícia do Vale Ltda.",
  total: "5900.00",
  sender: { id: id(9000), name: "Ana Exemplo" },
  received_at: "2026-12-28T14:05:00Z",
  reasons: [],
  ...changes,
})

const list = (items: CaseRow[], total = items.length, page = 1): CaseList => ({
  items,
  total,
  page,
  page_size: 25,
})

const unread = { number: null, supplier_name: null, total: null }

// Every status, with what a real queue holds in each
export const full = list([
  row(19, { ...unread, status: "received" }),
  row(18, { ...unread, status: "reading", type: "contract" }),
  row(17, { status: "checking", total: "1234567.89" }),
  row(16, {
    status: "waiting_review",
    supplier_name: "Embalagens Inventadas S.A.",
    reasons: failed("total_above_tolerance"),
  }),
  row(15, {
    status: "waiting_approval",
    total: "48250.40",
    sender: { id: id(9001), name: "Bruno Modelo" },
    reasons: failed("quantity_above_allowed", "no_delivery_record"),
  }),
  row(14, { status: "approved", type: "amendment", total: null }),
  row(13, { status: "rejected", supplier_name: "Transportes Imaginários ME" }),
  row(12, { status: "sent_back", type: "delivery_sheet", total: null }),
  row(11, { status: "posting", total: "0.00" }),
  row(10, { status: "posted" }),
])

const longName = "Metalurgica".repeat(6).slice(0, 60)

// What is missing, long or odd
export const edges = list([
  row(30, { ...unread, status: "checking" }),
  row(29, {
    status: "waiting_review",
    number: null,
    supplier_name: null,
    total: null,
    sender: { id: id(9002), name: null },
    reasons: failed("data_missing", "no_supplier"),
  }),
  row(28, {
    status: "waiting_approval",
    number: "123456789012345678901234567890",
    supplier_name: longName,
    total: "1234567.89",
    reasons: failed("same_number", "same_number"),
  }),
  row(27, { status: "posted", total: "0.00", reasons: failed("same_file") }),
  row(26, { status: "approved", type: "contract", total: "999.99" }),
  row(25, { status: "approved", type: "amendment", total: "999.99" }),
  row(24, {
    status: "waiting_review",
    type: "delivery_sheet",
    total: "999.99",
    reasons: failed("item_not_on_order"),
  }),
])

export const empty = list([])

export const sixty = (page: number) =>
  list(
    Array.from({ length: page < 3 ? 25 : 10 }, (_, index) =>
      row(100 + (page - 1) * 25 + index),
    ),
    60,
    page,
  )

export const queueUrl = /\/api\/v1\/cases(\?.*)?$/

export const serveQueue = (page: Page, answer: CaseList) =>
  page.route(queueUrl, (route) => route.fulfill({ json: answer }))
