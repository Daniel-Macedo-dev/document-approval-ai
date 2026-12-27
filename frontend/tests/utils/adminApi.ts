import { LoginService, UsersService } from "../../src/client"
import { firstSuperuser, firstSuperuserPassword } from "../config.ts"

const baseURL = process.env.PLAYWRIGHT_BASE_URL

export const superuserToken = async () => {
  const { data } = await LoginService.loginAccessToken({
    baseURL,
    body: { username: firstSuperuser, password: firstSuperuserPassword },
    throwOnError: true,
  })
  return data.access_token
}

export const createUser = async ({
  email,
  password,
}: {
  email: string
  password: string
}) => {
  const { data } = await UsersService.createUser({
    baseURL,
    auth: await superuserToken(),
    body: { email, password, full_name: "Original Full Name" },
    throwOnError: true,
  })
  return data
}
