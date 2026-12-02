import { apiRequest, type AuthenticatedUser } from "./auth-api";

export interface AdminUser extends AuthenticatedUser {
  created_at: string;
  updated_at: string;
}

export interface AdminUsersResponse {
  users: AdminUser[];
  total: number;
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

export async function approveAdminUser(userId: number): Promise<AdminUser> {
  const response = await apiRequest(
    `/api/admin/users/${userId}/approve`,
    { method: "POST" },
    "Não foi possível aprovar o Usuário.",
  );
  return (await response.json()) as AdminUser;
}

export async function rejectAdminUser(userId: number): Promise<AdminUser> {
  const response = await apiRequest(
    `/api/admin/users/${userId}/reject`,
    { method: "POST" },
    "Não foi possível recusar o Usuário.",
  );
  return (await response.json()) as AdminUser;
}

export async function disableAdminUser(userId: number): Promise<AdminUser> {
  const response = await apiRequest(
    `/api/admin/users/${userId}/disable`,
    { method: "POST" },
    "Não foi possível desativar o Usuário.",
  );
  return (await response.json()) as AdminUser;
}
