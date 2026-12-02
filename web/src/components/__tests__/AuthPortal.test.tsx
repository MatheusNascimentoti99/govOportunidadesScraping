import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthPortal } from "../AuthPortal";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AuthPortal — Cadastro de Usuário", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("permite solicitar cadastro e exibe aviso claro de aprovação pendente por um Admin", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      if (url === "/api/auth/register" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({
          email: "pesquisador@gov.br",
          password: "senha-segura-123",
          password_confirmation: "senha-segura-123",
        });
        return jsonResponse(
          {
            id: 10,
            email: "pesquisador@gov.br",
            role: "user",
            status: "pending",
            message: "Cadastro realizado com sucesso! Seu acesso aguarda aprovação por um Admin.",
          },
          201,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AuthPortal />);

    await user.click(await screen.findByRole("tab", { name: /solicitar acesso/i }));
    await user.type(screen.getByLabelText(/e-mail/i), "pesquisador@gov.br");
    await user.type(screen.getByLabelText(/^senha$/i), "senha-segura-123");
    await user.type(screen.getByLabelText(/confirmar senha/i), "senha-segura-123");
    await user.click(screen.getByRole("button", { name: /solicitar cadastro/i }));

    const statusBanner = await screen.findByRole("status");
    expect(statusBanner).toHaveTextContent(/aguarda aprovação/i);
    expect(statusBanner).toHaveTextContent(/admin/i);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/register",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("impede o envio e exibe mensagem clara quando a confirmação de senha não coincide", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(<AuthPortal initialTab="register" />);

    await user.type(await screen.findByLabelText(/e-mail/i), "pesquisador@gov.br");
    await user.type(screen.getByLabelText(/^senha$/i), "senha-segura-123");
    await user.type(screen.getByLabelText(/confirmar senha/i), "senha-diferente-456");

    expect(screen.getByText(/as senhas não coincidem/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /solicitar cadastro/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/as senhas não coincidem/i);
    expect(fetchMock).not.toHaveBeenCalledWith(
      "/api/auth/register",
      expect.anything(),
    );
  });

  it("exibe erro claro quando o e-mail já está cadastrado", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      if (url === "/api/auth/register" && init?.method === "POST") {
        return jsonResponse({ detail: "Este e-mail já está cadastrado." }, 409);
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AuthPortal initialTab="register" />);

    await user.type(await screen.findByLabelText(/e-mail/i), "duplicado@gov.br");
    await user.type(screen.getByLabelText(/^senha$/i), "senha-segura-123");
    await user.type(screen.getByLabelText(/confirmar senha/i), "senha-segura-123");
    await user.click(screen.getByRole("button", { name: /solicitar cadastro/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/já está cadastrado/i);
  });
});

describe("AuthPortal — Login e bloqueio por status", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it.each([
    ["pending", "Seu cadastro está pendente de aprovação por um Admin."],
    ["rejected", "Seu cadastro foi recusado por um Admin."],
  ])(
    "exibe explicação clara quando o login é bloqueado para Usuário com status %s",
    async (_status, detail) => {
      const user = userEvent.setup();
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
        const url = String(input);
        if (url === "/api/auth/me") {
          return jsonResponse({ detail: "Autenticação necessária." }, 401);
        }
        if (url === "/api/auth/login" && init?.method === "POST") {
          return jsonResponse({ detail }, 403);
        }
        throw new Error(`Chamada inesperada: ${url}`);
      });

      render(<AuthPortal initialTab="login" />);

      await user.type(await screen.findByLabelText(/e-mail/i), "bloqueado@gov.br");
      await user.type(screen.getByLabelText(/senha/i), "senha-segura-123");
      await user.click(screen.getByRole("button", { name: /^entrar$/i }));

      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent(detail);
      expect(screen.queryByRole("button", { name: /sair/i })).not.toBeInTheDocument();
    },
  );

  it("exibe erro ao tentar login com credenciais inválidas", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      if (url === "/api/auth/login" && init?.method === "POST") {
        return jsonResponse({ detail: "E-mail ou senha inválidos." }, 401);
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AuthPortal initialTab="login" />);

    await user.type(await screen.findByLabelText(/e-mail/i), "usuario@gov.br");
    await user.type(screen.getByLabelText(/senha/i), "senha-incorreta");
    await user.click(screen.getByRole("button", { name: /^entrar$/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/inválidos/i);
  });

  it("autentica Usuário aprovado e exibe o painel autenticado sem menção a desativação", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      if (url === "/api/auth/login" && init?.method === "POST") {
        return jsonResponse({
          id: 1,
          email: "admin@gov.br",
          role: "admin",
          status: "approved",
        });
      }
      if (url === "/api/interests") {
        return jsonResponse({ interests: [], total: 0 });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AuthPortal initialTab="login" />);

    await user.type(await screen.findByLabelText(/e-mail/i), "admin@gov.br");
    await user.type(screen.getByLabelText(/senha/i), "admin-segura-123");
    await user.click(screen.getByRole("button", { name: /^entrar$/i }));

    expect(await screen.findByText("admin@gov.br")).toBeInTheDocument();
    expect(screen.getByText("Admin")).toBeInTheDocument();
    expect(screen.queryByText(/desativação|desativado/i)).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/login",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
      }),
    );
  });

  it("exibe o link Esqueci minha senha apontando para /esqueci-senha apenas na aba de login", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(<AuthPortal initialTab="login" />);

    const forgotLink = await screen.findByRole("link", { name: /esqueci minha senha/i });
    expect(forgotLink).toHaveAttribute("href", "/esqueci-senha");

    await user.click(screen.getByRole("tab", { name: /solicitar acesso/i }));
    expect(screen.queryByRole("link", { name: /esqueci minha senha/i })).not.toBeInTheDocument();
  });

  it("exibe confirmação de sucesso no login após redefinição de senha sem autenticar automaticamente", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(
      <AuthPortal
        initialTab="login"
        initialSuccessNotice="Senha redefinida com sucesso. Faça login com sua nova senha."
      />,
    );

    const statusBanner = await screen.findByRole("status");
    expect(statusBanner).toHaveTextContent(/senha redefinida com sucesso/i);
    expect(screen.getByRole("button", { name: /^entrar$/i })).toBeInTheDocument();
  });
});

describe("AuthPortal — Persistência de sessão e Logout", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("mantém o Usuário autenticado ao recarregar quando /api/auth/me retorna sessão ativa", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/auth/me") {
        return jsonResponse({
          id: 42,
          email: "pesquisadora@gov.br",
          role: "user",
          status: "approved",
        });
      }
      if (String(input) === "/api/interests") {
        return jsonResponse({ interests: [], total: 0 });
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(<AuthPortal />);

    expect(await screen.findByText("pesquisadora@gov.br")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sair/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /seus interesses/i })).toBeInTheDocument();
  });

  it("encerra a sessão ao clicar em Sair e retorna à tela de login", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({
          id: 42,
          email: "pesquisadora@gov.br",
          role: "user",
          status: "approved",
        });
      }
      if (url === "/api/auth/logout" && init?.method === "POST") {
        return jsonResponse({ message: "Sessão encerrada com sucesso." });
      }
      if (url === "/api/interests") {
        return jsonResponse({ interests: [], total: 0 });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AuthPortal />);

    const logoutButton = await screen.findByRole("button", { name: /sair/i });
    await user.click(logoutButton);

    expect(await screen.findByRole("heading", { name: /acessar painel/i })).toBeInTheDocument();
    expect(screen.queryByText("pesquisadora@gov.br")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/logout",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
      }),
    );
  });
});
