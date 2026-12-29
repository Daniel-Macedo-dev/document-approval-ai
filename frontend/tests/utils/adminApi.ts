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

export const readUsers = async () => {
  const { data } = await UsersService.readUsers({
    baseURL,
    auth: await superuserToken(),
    query: { skip: 0, limit: 100 },
    throwOnError: true,
  })
  return data.data
}

export const switchOffUser = async (userId: string) => {
  await UsersService.updateUser({
    baseURL,
    auth: await superuserToken(),
    path: { user_id: userId },
    body: { is_active: false },
    throwOnError: true,
  })
}

export const deleteUser = async (userId: string) => {
  await UsersService.deleteUser({
    baseURL,
    auth: await superuserToken(),
    path: { user_id: userId },
    throwOnError: true,
  })
}
