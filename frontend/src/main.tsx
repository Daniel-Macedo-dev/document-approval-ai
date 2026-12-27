import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createRouter, RouterProvider } from "@tanstack/react-router"
import type { AxiosError } from "axios"
import { StrictMode } from "react"
import ReactDOM from "react-dom/client"
import { useTranslation } from "react-i18next"
import { client } from "./client/client.gen"
import { ThemeProvider } from "./components/theme-provider"
import { Toaster } from "./components/ui/sonner"
import { isLoggedIn } from "./hooks/useAuth"
import i18n from "./i18n"
import "./index.css"
import { routeTree } from "./routeTree.gen"

client.setConfig({
  auth: () => localStorage.getItem("access_token") || "",
})

// The answers that mean the login is no longer accepted
const isRefusedLogin = ({ response }: AxiosError<{ detail?: unknown }>) =>
  response?.status === 401 ||
  response?.status === 403 ||
  // A switched-off user. The login form gets the same answer, without a login.
  (response?.status === 400 &&
    response.data?.detail === "Inactive user" &&
    isLoggedIn())

// Every API call passes here, including the ones made by route guards
client.instance.interceptors.response.use(undefined, (error: AxiosError) => {
  if (isRefusedLogin(error as AxiosError<{ detail?: unknown }>)) {
    localStorage.removeItem("access_token")
    window.location.href = "/login"
  }
  return Promise.reject(error)
})

const queryClient = new QueryClient()

const router = createRouter({ routeTree })
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router
  }
}

// Page titles are built by the routes, so they are built again
i18n.on("languageChanged", () => router.invalidate())

function Notices() {
  const { t } = useTranslation()
  return (
    <Toaster
      closeButton
      containerAriaLabel={t("toast.region")}
      toastOptions={{ closeButtonAriaLabel: t("toast.close") }}
    />
  )
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider defaultTheme="dark" storageKey="vite-ui-theme">
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
        <Notices />
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
