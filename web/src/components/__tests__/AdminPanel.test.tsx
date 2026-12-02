import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AdminPanel } from "../AdminPanel";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AdminPanel — Controle de acesso", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("nega acesso a visitante não autenticado sem consultar /api/admin/users", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Autenticação necessária." }, 401);
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    expect(await screen.findByRole("heading", { name: /acesso negado/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /fazer login/i })).toHaveAttribute("href", "/login");
    expect(fetchMock).not.toHaveBeenCalledWith("/api/admin/users", expect.anything());
  });

  it("nega acesso a Usuário comum autenticado sem consultar /api/admin/users", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse({
          id: 2,
          email: "pesquisador@gov.br",
          role: "user",
          status: "active",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    expect(await screen.findByRole("heading", { name: /acesso negado/i })).toBeInTheDocument();
    expect(screen.getByText(/restrito a admin/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /voltar ao painel/i })).toHaveAttribute("href", "/");
    expect(fetchMock).not.toHaveBeenCalledWith("/api/admin/users", expect.anything());
  });
});

const SAMPLE_ADMIN = {
  id: 1,
  email: "admin@gov.br",
  role: "admin",
  status: "active",
} as const;

const SAMPLE_USERS = [
  {
    id: 1,
    email: "admin@gov.br",
    role: "admin",
    status: "active",
    created_at: "2026-12-01T10:00:00+00:00",
    updated_at: "2026-12-01T10:00:00+00:00",
  },
  {
    id: 2,
    email: "pendente@gov.br",
    role: "user",
    status: "pending",
    created_at: "2026-12-01T11:00:00+00:00",
    updated_at: "2026-12-01T11:00:00+00:00",
  },
  {
    id: 3,
    email: "ativo@gov.br",
    role: "user",
    status: "active",
    created_at: "2026-12-01T12:00:00+00:00",
    updated_at: "2026-12-01T12:00:00+00:00",
  },
  {
    id: 4,
    email: "recusado@gov.br",
    role: "user",
    status: "rejected",
    created_at: "2026-12-01T13:00:00+00:00",
    updated_at: "2026-12-01T13:00:00+00:00",
  },
  {
    id: 5,
    email: "desativado@gov.br",
    role: "user",
    status: "disabled",
    created_at: "2026-12-01T14:00:00+00:00",
    updated_at: "2026-12-01T14:00:00+00:00",
  },
] as const;

describe("AdminPanel — Listagem de Usuários em todos os status", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("exibe Usuários em todos os status com ações compatíveis para cada estado", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse(SAMPLE_ADMIN);
      }
      if (url === "/api/admin/users") {
        return jsonResponse({ users: SAMPLE_USERS, total: SAMPLE_USERS.length });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    expect(pendingRow).not.toBeNull();
    expect(within(pendingRow!).getByText("Pendente")).toBeInTheDocument();
    expect(within(pendingRow!).getByRole("button", { name: /^aprovar$/i })).toBeInTheDocument();
    expect(within(pendingRow!).getByRole("button", { name: /^recusar$/i })).toBeInTheDocument();

    const activeRow = screen.getByText("ativo@gov.br").closest("tr");
    expect(activeRow).not.toBeNull();
    expect(within(activeRow!).getByText("Ativo")).toBeInTheDocument();
    expect(within(activeRow!).getByRole("button", { name: /^desativar$/i })).toBeInTheDocument();

    const selfAdminRow = screen.getByText("admin@gov.br", { selector: "td" }).closest("tr");
    expect(selfAdminRow).not.toBeNull();
    expect(within(selfAdminRow!).queryByRole("button", { name: /desativar/i })).not.toBeInTheDocument();

    const rejectedRow = screen.getByText("recusado@gov.br").closest("tr");
    expect(rejectedRow).not.toBeNull();
    expect(within(rejectedRow!).getByText("Recusado")).toBeInTheDocument();
    expect(within(rejectedRow!).queryByRole("button")).not.toBeInTheDocument();

    const disabledRow = screen.getByText("desativado@gov.br").closest("tr");
    expect(disabledRow).not.toBeNull();
    expect(within(disabledRow!).getByText("Desativado")).toBeInTheDocument();
    expect(within(disabledRow!).queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("AdminPanel — Ações de aprovação, recusa e desativação", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("aprova Usuário pendente e atualiza o status visivelmente para Ativo", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse(SAMPLE_ADMIN);
      }
      if (url === "/api/admin/users") {
        return jsonResponse({ users: SAMPLE_USERS, total: SAMPLE_USERS.length });
      }
      if (url === "/api/admin/users/2/approve" && init?.method === "POST") {
        return jsonResponse({
          ...SAMPLE_USERS[1],
          status: "active",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    await user.click(within(pendingRow!).getByRole("button", { name: /^aprovar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/pendente@gov\.br/i);
    const updatedRow = screen.getByText("pendente@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Ativo")).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button", { name: /^aprovar$/i })).not.toBeInTheDocument();
    expect(within(updatedRow!).getByRole("button", { name: /^desativar$/i })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/2/approve",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("recusa Usuário pendente e atualiza o status visivelmente para Recusado", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse(SAMPLE_ADMIN);
      }
      if (url === "/api/admin/users") {
        return jsonResponse({ users: SAMPLE_USERS, total: SAMPLE_USERS.length });
      }
      if (url === "/api/admin/users/2/reject" && init?.method === "POST") {
        return jsonResponse({
          ...SAMPLE_USERS[1],
          status: "rejected",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    await user.click(within(pendingRow!).getByRole("button", { name: /^recusar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/pendente@gov\.br/i);
    const updatedRow = screen.getByText("pendente@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Recusado")).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/2/reject",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("desativa Usuário ativo e atualiza o status visivelmente para Desativado", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse(SAMPLE_ADMIN);
      }
      if (url === "/api/admin/users") {
        return jsonResponse({ users: SAMPLE_USERS, total: SAMPLE_USERS.length });
      }
      if (url === "/api/admin/users/3/disable" && init?.method === "POST") {
        return jsonResponse({
          ...SAMPLE_USERS[2],
          status: "disabled",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    const activeRow = (await screen.findByText("ativo@gov.br")).closest("tr");
    await user.click(within(activeRow!).getByRole("button", { name: /^desativar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/ativo@gov\.br/i);
    const updatedRow = screen.getByText("ativo@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Desativado")).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/3/disable",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("exibe erro claro quando a API recusa a transição de status", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") {
        return jsonResponse(SAMPLE_ADMIN);
      }
      if (url === "/api/admin/users") {
        return jsonResponse({ users: SAMPLE_USERS, total: SAMPLE_USERS.length });
      }
      if (url === "/api/admin/users/2/approve" && init?.method === "POST") {
        return jsonResponse(
          { detail: "Apenas Usuários com status pendente podem ser aprovados." },
          409,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    await user.click(within(pendingRow!).getByRole("button", { name: /^aprovar$/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/apenas usuários com status pendente/i);
    expect(within(pendingRow!).getByText("Pendente")).toBeInTheDocument();
  });
});
