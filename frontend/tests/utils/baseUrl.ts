// Where the tests find the application: the Vite development server, unless
// PLAYWRIGHT_BASE_URL says otherwise.
export const baseURL =
  process.env.PLAYWRIGHT_BASE_URL || "http://localhost:5173"
