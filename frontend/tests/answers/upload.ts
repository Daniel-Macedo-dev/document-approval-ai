import type { Page } from "@playwright/test"

import type {
  DocumentAccepted,
  Refusal,
  Role,
  UserPublic,
} from "../../src/client"
import { row } from "./queue"

// Fixed answers of GET /users/me and POST /documents. Everything is invented.

const user = (role: Role): UserPublic => ({
  id: row(1).sender.id,
  email: "ana@example.com",
  full_name: "Ana Exemplo",
  role,
  approval_level: role === "approver" ? 1 : null,
})

export const serveUser = (page: Page, role: Role) =>
  page.route("**/api/v1/users/me", (route) =>
    route.fulfill({ json: user(role) }),
  )

export const uploadUrl = /\/api\/v1\/documents$/

export const accepted: DocumentAccepted = { case_id: row(2).id }

export const unsafe: Refusal = {
  code: "unsafe_file",
  detail: "Only a PDF can be sent.",
}

export const pdf = (name: string) => ({
  name,
  mimeType: "application/pdf",
  buffer: Buffer.from("%PDF-1.4 invented"),
})
