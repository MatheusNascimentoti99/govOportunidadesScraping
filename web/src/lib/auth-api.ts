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

export interface ForgotPasswordResult {
  message: string;
}

export interface ResetPasswordValidateResult {
  valid: boolean;
  message: string;
}

export interface ResetPasswordResult {
  message: string;
}

export const INVALID_RESET_TOKEN_MESSAGE =
  "Este link de redefinição de senha é inválido ou expirou. Solicite um novo link.";

export const RESET_PASSWORD_SUCCESS_MESSAGE =
  "Senha redefinida com sucesso. Faça login com sua nova senha.";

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

export async function registerUser(
  email: string,
  password: string,
  passwordConfirmation: string,
): Promise<RegisterResult> {
  const response = await apiRequest(
    "/api/auth/register",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email,
        password,
        password_confirmation: passwordConfirmation,
      }),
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

export async function requestPasswordReset(email: string): Promise<ForgotPasswordResult> {
  const response = await apiRequest(
    "/api/auth/forgot-password",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    },
    "Não foi possível enviar o e-mail de recuperação no momento. Tente novamente em instantes.",
  );
  return (await response.json()) as ForgotPasswordResult;
}

export async function validateResetPasswordToken(
  token: string,
): Promise<ResetPasswordValidateResult> {
  const response = await apiRequest(
    "/api/auth/reset-password/validate",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    },
    INVALID_RESET_TOKEN_MESSAGE,
  );
  return (await response.json()) as ResetPasswordValidateResult;
}

export async function confirmPasswordReset(
  token: string,
  password: string,
  passwordConfirmation: string,
): Promise<ResetPasswordResult> {
  const response = await apiRequest(
    "/api/auth/reset-password",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        token,
        password,
        password_confirmation: passwordConfirmation,
      }),
    },
    "Não foi possível redefinir a senha. Tente novamente.",
  );
  return (await response.json()) as ResetPasswordResult;
}
