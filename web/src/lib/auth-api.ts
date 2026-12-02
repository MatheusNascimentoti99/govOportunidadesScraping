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
  const response = await fetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    const message = await parseErrorMessage(response, "Não foi possível concluir o cadastro.");
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as RegisterResult;
}

export async function loginUser(email: string, password: string): Promise<AuthenticatedUser> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    const message = await parseErrorMessage(response, "Não foi possível realizar o login.");
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as AuthenticatedUser;
}

export async function logoutUser(): Promise<void> {
  const response = await fetch("/api/auth/logout", {
    method: "POST",
    credentials: "include",
  });

  if (!response.ok) {
    const message = await parseErrorMessage(response, "Não foi possível encerrar a sessão.");
    throw new ApiError(message, response.status);
  }
}
