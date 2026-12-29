import type { CaseCheck, ReadField } from "@/client"
import type { Place } from "./DocumentViewer"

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
): Selection => {
  // On a fail, a part that could not be checked is not what failed
  const findings =
    check.result === "fail"
      ? check.findings.filter(({ found }) => found.missing === undefined)
      : check.findings
  // All the values of the first finding that is on the paper, on one page
  const places = findings
    .map((finding) =>
      finding.fields.flatMap(
        (name) => placeOf(fields.find((field) => field.name === name)) ?? [],
      ),
    )
    .find((found) => found.length)
  const page = places?.[0].page
  return {
    key: check.rule,
    place: page
      ? {
          page,
          boxes: places.filter((p) => p.page === page).flatMap((p) => p.boxes),
        }
      : null,
  }
}
