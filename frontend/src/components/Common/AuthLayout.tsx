import { Appearance } from "./Appearance"
import { Brand } from "./Brand"
import { LanguageMenu } from "./LanguageMenu"

interface AuthLayoutProps {
  children: React.ReactNode
}

export function AuthLayout({ children }: AuthLayoutProps) {
  return (
    <div className="flex min-h-svh flex-col">
      <div className="flex justify-end gap-1 p-1.5 [&>button]:h-11 [&>button]:min-w-11">
        <LanguageMenu />
        <Appearance />
      </div>
      <main className="mx-auto flex w-full max-w-sm flex-col gap-8 px-4 pt-[10vh] pb-8">
        <Brand />
        {children}
      </main>
    </div>
  )
}
