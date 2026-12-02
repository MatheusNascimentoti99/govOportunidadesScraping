import { apiRequest, type AuthenticatedUser } from "./auth-api";

export interface AdminUser extends AuthenticatedUser {
  created_at: string;
  updated_at: string;
}

export interface AdminUsersResponse {
  users: AdminUser[];
  total: number;
}

async function postAdminUserAction(
  userId: number,
  action: "approve" | "reject" | "disable",
  fallbackError: string,
): Promise<AdminUser> {
  const response = await apiRequest(
    `/api/admin/users/${userId}/${action}`,
    { method: "POST" },
    fallbackError,
  );
  return (await response.json()) as AdminUser;
}

export async function fetchAdminUsers(): Promise<AdminUser[]> {
  const response = await apiRequest(
    "/api/admin/users",
    { method: "GET" },
    "Não foi possível carregar a lista de Usuários.",
  );
  const data = (await response.json()) as AdminUsersResponse;
  return data.users;
}

export function approveAdminUser(userId: number): Promise<AdminUser> {
  return postAdminUserAction(userId, "approve", "Não foi possível aprovar o Usuário.");
}

export function rejectAdminUser(userId: number): Promise<AdminUser> {
  return postAdminUserAction(userId, "reject", "Não foi possível recusar o Usuário.");
}

export function disableAdminUser(userId: number): Promise<AdminUser> {
  return postAdminUserAction(userId, "disable", "Não foi possível desativar o Usuário.");
}
