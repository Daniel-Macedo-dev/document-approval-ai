import { LoginService, UsersService, type UserUpdate } from "../../src/client"
import { firstSuperuser, firstSuperuserPassword } from "../config.ts"
import { baseURL } from "./baseUrl.ts"

export const userToken = async (username: string, password: string) => {
  const { data } = await LoginService.loginAccessToken({
    baseURL,
    body: { username, password },
    throwOnError: true,
  })
  return data.access_token
}

export const superuserToken = () =>
  userToken(firstSuperuser, firstSuperuserPassword)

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

export const changeUser = async (userId: string, body: UserUpdate) => {
  await UsersService.updateUser({
    baseURL,
    auth: await superuserToken(),
    path: { user_id: userId },
    body,
    throwOnError: true,
  })
}

export const switchOffUser = (userId: string) =>
  changeUser(userId, { is_active: false })

export const deleteUser = async (userId: string) => {
  await UsersService.deleteUser({
    baseURL,
    auth: await superuserToken(),
    path: { user_id: userId },
    throwOnError: true,
  })
}
