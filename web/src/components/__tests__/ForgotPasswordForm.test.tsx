import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ForgotPasswordForm } from "../ForgotPasswordForm";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ForgotPasswordForm — Solicitação de recuperação de senha", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("envia o e-mail para /api/auth/forgot-password e exibe a mensagem genérica de sucesso", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/forgot-password" && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toEqual({
          email: "pesquisador@gov.br",
        });
        return jsonResponse({
          message:
            "Se este e-mail estiver cadastrado, enviaremos as instruções de recuperação de senha.",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<ForgotPasswordForm />);

    await user.type(screen.getByLabelText(/e-mail/i), "  pesquisador@gov.br  ");
    await user.click(screen.getByRole("button", { name: /enviar link de recuperação/i }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent(/se este e-mail estiver cadastrado/i);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/forgot-password",
      expect.objectContaining({ method: "POST" }),
    );
    expect(screen.getByRole("link", { name: /voltar para o login/i })).toHaveAttribute(
      "href",
      "/login",
    );
  });

  it("exibe erro amigável quando o serviço SMTP está indisponível (503)", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      if (String(input) === "/api/auth/forgot-password" && init?.method === "POST") {
        return jsonResponse(
          {
            detail:
              "Não foi possível enviar o e-mail de recuperação no momento. Tente novamente em instantes.",
          },
          503,
        );
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(<ForgotPasswordForm />);

    await user.type(screen.getByLabelText(/e-mail/i), "usuario@gov.br");
    await user.click(screen.getByRole("button", { name: /enviar link de recuperação/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/não foi possível enviar o e-mail de recuperação/i);
  });
});
