import type { CaseCheck, ReadField } from "@/client"

export type Place = { page: number; boxes: number[][] }

// What is selected (a rule or a field name) and where it is on the paper
export type Selection = { key: string; place: Place | null }

const placeOf = (field?: ReadField): Place | null =>
  field?.page && field.boxes?.length
    ? { page: field.page, boxes: field.boxes }
    : null

export const fieldSelection = (field: ReadField): Selection => ({
  key: field.name,
  place: placeOf(field),
})

export const checkSelection = (
  check: CaseCheck,
  fields: ReadField[],
): Selection => ({
  key: check.rule,
  place:
    check.findings
      .flatMap((finding) => finding.fields)
      .map((name) => placeOf(fields.find((field) => field.name === name)))
      .find(Boolean) ?? null,
})
