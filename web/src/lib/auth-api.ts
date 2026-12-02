export type UserRole = "user" | "admin";
export type UserStatus = "pending" | "active" | "rejected" | "disabled";

export interface AuthenticatedUser {
  id: number;
  email: string;
  role: UserRole;
  status: UserStatus;
}

export interface RegisterResult extends AuthenticatedUser {
  message: string;
}

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function parseErrorMessage(response: Response, fallback: string): Promise<string> {
  try {
    const data = (await response.json()) as {
      detail?: string | Array<{ msg?: string }>;
    };
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      const firstMsg = data.detail[0]?.msg;
      if (firstMsg) {
        return firstMsg;
      }
    }
  } catch {
    // ignore JSON parse failure and use fallback
  }
  return fallback;
}

export async function apiRequest(
  path: string,
  init: RequestInit,
  fallbackError: string,
): Promise<Response> {
  const response = await fetch(path, {
    credentials: "include",
    ...init,
  });

  if (!response.ok) {
    const message = await parseErrorMessage(response, fallbackError);
    throw new ApiError(message, response.status);
  }
  return response;
}

export async function fetchCurrentUser(): Promise<AuthenticatedUser | null> {
  const response = await fetch("/api/auth/me", {
    method: "GET",
    credentials: "include",
  });

  if (response.status === 401) {
    return null;
  }
  if (!response.ok) {
    const message = await parseErrorMessage(response, "Não foi possível verificar a sessão atual.");
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as AuthenticatedUser;
}

export async function registerUser(email: string, password: string): Promise<RegisterResult> {
  const response = await apiRequest(
    "/api/auth/register",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    },
    "Não foi possível concluir o cadastro.",
  );
  return (await response.json()) as RegisterResult;
}

export async function loginUser(email: string, password: string): Promise<AuthenticatedUser> {
  const response = await apiRequest(
    "/api/auth/login",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    },
    "Não foi possível realizar o login.",
  );
  return (await response.json()) as AuthenticatedUser;
}

export async function logoutUser(): Promise<void> {
  await apiRequest(
    "/api/auth/logout",
    { method: "POST" },
    "Não foi possível encerrar a sessão.",
  );
}
