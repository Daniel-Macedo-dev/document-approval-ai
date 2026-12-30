import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"

import {
  type Body_login_login_access_token as AccessToken,
  LoginService,
  type UserPublic,
  UsersService,
} from "@/client"
import { handleError } from "@/utils"
import useCustomToast from "./useCustomToast"

// The only reader of the stored login. A blank value is no login.
const storedLogin = () => {
  const token = localStorage.getItem("access_token")
  return token?.trim() ? token : null
}

const isLoggedIn = () => {
  return storedLogin() !== null
}

const useAuth = () => {
  const navigate = useNavigate()
  const { showErrorToast } = useCustomToast()
  const queryClient = useQueryClient()

  const { data: user } = useQuery<UserPublic | null, Error>({
    queryKey: ["currentUser"],
    queryFn: async () => (await UsersService.readUserMe()).data,
    enabled: isLoggedIn(),
  })

  const login = async (data: AccessToken) => {
    const response = await LoginService.loginAccessToken({
      body: data,
    })
    // Nothing loaded for an earlier login may reach this one
    queryClient.clear()
    localStorage.setItem("access_token", response.data.access_token)
  }

  const loginMutation = useMutation({
    mutationFn: login,
    onSuccess: () => {
      navigate({ to: "/" })
    },
    onError: handleError.bind(showErrorToast),
  })

  const logout = async () => {
    localStorage.removeItem("access_token")
    await navigate({ to: "/login" })
    // Nothing of this person stays in memory. Only now, with their screens gone:
    // one still there would ask again, with no login
    queryClient.clear()
  }

  return {
    loginMutation,
    logout,
    user,
  }
}

export { isLoggedIn, storedLogin }
export default useAuth
