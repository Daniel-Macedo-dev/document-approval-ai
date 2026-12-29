import { CircleCheck, CircleDashed, OctagonX } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { type CheckResult, useWords } from "@/i18n/words"
import { cn } from "@/lib/utils"

// Told apart without colour: the icon, the word and the dashed border
const looks = {
  pass: {
    icon: CircleCheck,
    className: "border-pass bg-pass-surface text-pass",
  },
  fail: { icon: OctagonX, className: "border-fail bg-fail-surface text-fail" },
  cannot_check: {
    icon: CircleDashed,
    className:
      "border-dashed border-unchecked bg-unchecked-surface text-unchecked",
  },
}

export function ResultMark({ result }: { result: CheckResult }) {
  const words = useWords()
  const { icon: Icon, className } = looks[result]
  return (
    <Badge variant="outline" className={cn("rounded-sm", className)}>
      <Icon aria-hidden className="size-3.5!" />
      {words.result[result]}
    </Badge>
  )
}
