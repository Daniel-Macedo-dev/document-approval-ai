import {
  Ban,
  BookCheck,
  Check,
  Eye,
  Hourglass,
  Inbox,
  ListChecks,
  ScanText,
  Send,
  Undo2,
} from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { type Status, useWords } from "@/i18n/words"

const icons = {
  received: Inbox,
  reading: ScanText,
  checking: ListChecks,
  waiting_review: Eye,
  waiting_approval: Hourglass,
  approved: Check,
  rejected: Ban,
  sent_back: Undo2,
  posting: Send,
  posted: BookCheck,
}

// No colour of its own; only a case that waits for a person stands out
export function StatusMark({ status }: { status: Status }) {
  const words = useWords()
  const Icon = icons[status]
  const waits = status === "waiting_review" || status === "waiting_approval"
  return (
    <Badge
      variant="outline"
      className={waits ? "bg-foreground text-background" : ""}
    >
      <Icon aria-hidden />
      {words.status[status]}
    </Badge>
  )
}
