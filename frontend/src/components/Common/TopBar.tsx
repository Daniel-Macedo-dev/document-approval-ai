import { Link } from "@tanstack/react-router"
import { useTranslation } from "react-i18next"

import useAuth from "@/hooks/useAuth"
import { Appearance } from "./Appearance"
import { Brand } from "./Brand"
import { LanguageMenu } from "./LanguageMenu"
import { UserMenu } from "./UserMenu"

export function TopBar() {
  const { t } = useTranslation()
  const { user } = useAuth()

  // A new section is one more line here
  const sections = [
    { to: "/", label: t("nav.queue"), allowed: true },
    {
      to: "/admin",
      label: t("nav.admin"),
      allowed: user?.role === "administrator",
    },
  ] as const

  return (
    <header className="sticky top-0 z-10 flex h-12 items-center gap-3 border-b bg-background px-3 md:gap-6 md:px-6">
      <Link to="/" className="-mx-2 flex h-11 items-center rounded-sm px-2">
        <Brand compact />
      </Link>
      <nav aria-label={t("nav.label")} className="flex h-full gap-1">
        {sections
          .filter((section) => section.allowed)
          .map((section) => (
            <Link
              key={section.to}
              to={section.to}
              // Every address begins with "/": only the queue's own is current
              activeOptions={{
                exact: section.to === "/",
                includeSearch: false,
              }}
              className="flex items-center border-y-2 border-transparent px-2 text-sm text-muted-foreground -outline-offset-4! hover:text-foreground data-[status=active]:border-b-primary data-[status=active]:text-foreground"
            >
              {section.label}
            </Link>
          ))}
      </nav>
      <div className="ml-auto flex items-center gap-1 [&>button]:h-11 [&>button]:min-w-11">
        <LanguageMenu />
        <Appearance />
        <UserMenu />
      </div>
    </header>
  )
}
