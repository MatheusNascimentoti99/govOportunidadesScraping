import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ResetPasswordForm } from "../ResetPasswordForm";

const pushMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: pushMock,
  }),
}));

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ResetPasswordForm — Validação prévia do token e redefinição de senha", () => {
  beforeEach(() => {
    pushMock.mockReset();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("exibe erro amigável com link para /esqueci-senha sem mostrar o formulário quando o token está ausente", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    render(<ResetPasswordForm token={null} />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/inválido|ausente/i);
    expect(screen.getByRole("link", { name: /solicitar novo link/i })).toHaveAttribute(
      "href",
      "/esqueci-senha",
    );
    expect(screen.queryByLabelText(/nova senha/i)).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("valida o token via POST (sem query string) e exibe erro com atalho para /esqueci-senha quando inválido/expirado/usado/bloqueado", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/reset-password/validate" && init?.method === "POST") {
        expect(url).not.toContain("?");
        expect(JSON.parse(String(init.body))).toEqual({ token: "token-expirado-123" });
        return jsonResponse(
          {
            detail:
              "Este link de redefinição de senha é inválido ou expirou. Solicite um novo link.",
          },
          400,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<ResetPasswordForm token="token-expirado-123" />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/inválido ou expirou/i);
    expect(screen.getByRole("link", { name: /solicitar novo link/i })).toHaveAttribute(
      "href",
      "/esqueci-senha",
    );
    expect(screen.queryByLabelText(/^nova senha$/i)).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/reset-password/validate",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("valida imediatamente Nova senha (8 a 72 bytes UTF-8) e Confirmar nova senha antes de enviar", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/reset-password/validate" && init?.method === "POST") {
        return jsonResponse({ valid: true, message: "Link de redefinição válido." });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<ResetPasswordForm token="token-valido-123" />);

    const newPasswordInput = await screen.findByLabelText(/^nova senha$/i);
    const confirmInput = screen.getByLabelText(/confirmar nova senha/i);
    const submitButton = screen.getByRole("button", { name: /redefinir senha/i });

    // Senha curta (< 8 bytes UTF-8)
    await user.type(newPasswordInput, "1234567");
    expect(screen.getByText(/pelo menos 8 bytes utf-8/i)).toBeInTheDocument();

    // Senha exatamente com 8 bytes UTF-8 ("áááá" = 4 chars, 8 bytes) é válida
    await user.clear(newPasswordInput);
    await user.type(newPasswordInput, "áááá");
    expect(screen.queryByText(/pelo menos 8 bytes utf-8/i)).not.toBeInTheDocument();

    // Senha acima de 72 bytes UTF-8 ("á" * 37 = 74 bytes)
    await user.clear(newPasswordInput);
    await user.type(newPasswordInput, "á".repeat(37));
    expect(screen.getByText(/72 bytes/i)).toBeInTheDocument();

    // Confirmação divergente
    await user.clear(newPasswordInput);
    await user.type(newPasswordInput, "nova-senha-segura-123");
    await user.type(confirmInput, "outra-senha-456");
    expect(screen.getByText(/as senhas não coincidem/i)).toBeInTheDocument();

    await user.click(submitButton);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/as senhas não coincidem/i);
    expect(fetchMock).not.toHaveBeenCalledWith("/api/auth/reset-password", expect.anything());
  });

  it("conclui a redefinição, exibe sucesso e redireciona para /login sem login automático", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/reset-password/validate" && init?.method === "POST") {
        return jsonResponse({ valid: true, message: "Link de redefinição válido." });
      }
      if (url === "/api/auth/reset-password" && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toEqual({
          token: "token-valido-123",
          password: "nova-senha-segura-456",
          password_confirmation: "nova-senha-segura-456",
        });
        return jsonResponse({
          message: "Senha redefinida com sucesso. Faça login com sua nova senha.",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<ResetPasswordForm token="token-valido-123" />);

    await user.type(await screen.findByLabelText(/^nova senha$/i), "nova-senha-segura-456");
    await user.type(screen.getByLabelText(/confirmar nova senha/i), "nova-senha-segura-456");
    await user.click(screen.getByRole("button", { name: /redefinir senha/i }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent(/senha redefinida com sucesso/i);
    expect(pushMock).toHaveBeenCalledWith("/login?reset=success");
    expect(fetchMock).not.toHaveBeenCalledWith("/api/auth/login", expect.anything());
  });

  it("exibe erro com atalho para /esqueci-senha se o token expirar ou for consumido antes da confirmação", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/reset-password/validate" && init?.method === "POST") {
        return jsonResponse({ valid: true, message: "Link de redefinição válido." });
      }
      if (url === "/api/auth/reset-password" && init?.method === "POST") {
        return jsonResponse(
          {
            detail:
              "Este link de redefinição de senha é inválido ou expirou. Solicite um novo link.",
          },
          400,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<ResetPasswordForm token="token-expira-no-meio" />);

    await user.type(await screen.findByLabelText(/^nova senha$/i), "nova-senha-segura-456");
    await user.type(screen.getByLabelText(/confirmar nova senha/i), "nova-senha-segura-456");
    await user.click(screen.getByRole("button", { name: /redefinir senha/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/inválido ou expirou/i);
    expect(screen.getByRole("link", { name: /solicitar novo link/i })).toHaveAttribute(
      "href",
      "/esqueci-senha",
    );
    expect(pushMock).not.toHaveBeenCalled();
  });
});
