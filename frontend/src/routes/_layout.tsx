import { createFileRoute, Outlet, redirect } from "@tanstack/react-router"

import { TopBar } from "@/components/Common/TopBar"
import { isLoggedIn } from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout")({
  component: Layout,
  beforeLoad: async () => {
    if (!isLoggedIn()) {
      throw redirect({
        to: "/login",
      })
    }
  },
})

// The content takes the whole width; a screen limits its own when it needs to
function Layout() {
  return (
    <>
      <TopBar />
      <main className="px-4 py-6 md:px-6">
        <Outlet />
      </main>
    </>
  )
}
