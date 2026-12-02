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

const SAMPLE_ADMIN = {
  id: 1,
  email: "admin@gov.br",
  role: "admin",
  status: "approved",
} as const;

const SAMPLE_USERS = [
  {
    id: 1,
    email: "admin@gov.br",
    role: "admin",
    status: "approved",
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
    email: "aprovado@gov.br",
    role: "user",
    status: "approved",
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
] as const;

type ActionResponder = (url: string, init?: RequestInit) => Response | undefined;

function mockAdminFetch(onAction?: ActionResponder) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    if (url === "/api/auth/me") {
      return jsonResponse(SAMPLE_ADMIN);
    }
    if (url === "/api/admin/users") {
      return jsonResponse({ users: SAMPLE_USERS, total: SAMPLE_USERS.length });
    }
    const actionResponse = onAction?.(url, init);
    if (actionResponse) {
      return actionResponse;
    }
    throw new Error(`Chamada inesperada: ${url}`);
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
          status: "approved",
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

describe("AdminPanel — Listagem de Usuários nos 3 status canônicos", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("exibe selos Pendente, Aprovado e Recusado com ações coerentes por linha e sem menção a desativação", async () => {
    mockAdminFetch();

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    expect(pendingRow).not.toBeNull();
    expect(within(pendingRow!).getByText("Pendente")).toBeInTheDocument();
    expect(within(pendingRow!).getByRole("button", { name: /^aprovar$/i })).toBeInTheDocument();
    expect(within(pendingRow!).getByRole("button", { name: /^recusar$/i })).toBeInTheDocument();

    const approvedRow = screen.getByText("aprovado@gov.br").closest("tr");
    expect(approvedRow).not.toBeNull();
    expect(within(approvedRow!).getByText("Aprovado")).toBeInTheDocument();
    expect(within(approvedRow!).getByRole("button", { name: /^recusar$/i })).toBeInTheDocument();
    expect(within(approvedRow!).queryByRole("button", { name: /^aprovar$/i })).not.toBeInTheDocument();

    const selfAdminRow = screen.getByText("admin@gov.br", { selector: "td" }).closest("tr");
    expect(selfAdminRow).not.toBeNull();
    expect(within(selfAdminRow!).getByText("Aprovado")).toBeInTheDocument();
    expect(within(selfAdminRow!).queryByRole("button")).not.toBeInTheDocument();
    expect(within(selfAdminRow!).getByText("—")).toBeInTheDocument();

    const rejectedRow = screen.getByText("recusado@gov.br").closest("tr");
    expect(rejectedRow).not.toBeNull();
    expect(within(rejectedRow!).getByText("Recusado")).toBeInTheDocument();
    expect(within(rejectedRow!).getByRole("button", { name: /^aprovar$/i })).toBeInTheDocument();
    expect(within(rejectedRow!).queryByRole("button", { name: /^recusar$/i })).not.toBeInTheDocument();

    expect(screen.queryByText(/^ativo$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/desativad|desativar|desativação/i)).not.toBeInTheDocument();
  });
});

describe("AdminPanel — Ações de aprovação e recusa", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("aprova Usuário pendente e atualiza o selo para Aprovado com botão Recusar", async () => {
    const user = userEvent.setup();
    const fetchMock = mockAdminFetch((url, init) => {
      if (url === "/api/admin/users/2/approve" && init?.method === "POST") {
        return jsonResponse({ ...SAMPLE_USERS[1], status: "approved" });
      }
    });

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    await user.click(within(pendingRow!).getByRole("button", { name: /^aprovar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/pendente@gov\.br/i);
    const updatedRow = screen.getByText("pendente@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Aprovado")).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button", { name: /^aprovar$/i })).not.toBeInTheDocument();
    expect(within(updatedRow!).getByRole("button", { name: /^recusar$/i })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/2/approve",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("recusa Usuário pendente e atualiza o selo para Recusado com botão Aprovar", async () => {
    const user = userEvent.setup();
    const fetchMock = mockAdminFetch((url, init) => {
      if (url === "/api/admin/users/2/reject" && init?.method === "POST") {
        return jsonResponse({ ...SAMPLE_USERS[1], status: "rejected" });
      }
    });

    render(<AdminPanel />);

    const pendingRow = (await screen.findByText("pendente@gov.br")).closest("tr");
    await user.click(within(pendingRow!).getByRole("button", { name: /^recusar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/pendente@gov\.br/i);
    const updatedRow = screen.getByText("pendente@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Recusado")).toBeInTheDocument();
    expect(within(updatedRow!).getByRole("button", { name: /^aprovar$/i })).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button", { name: /^recusar$/i })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/2/reject",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("recusa Usuário já aprovado via /reject e atualiza o selo para Recusado com botão Aprovar", async () => {
    const user = userEvent.setup();
    const fetchMock = mockAdminFetch((url, init) => {
      if (url === "/api/admin/users/3/reject" && init?.method === "POST") {
        return jsonResponse({ ...SAMPLE_USERS[2], status: "rejected" });
      }
    });

    render(<AdminPanel />);

    const approvedRow = (await screen.findByText("aprovado@gov.br")).closest("tr");
    await user.click(within(approvedRow!).getByRole("button", { name: /^recusar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/aprovado@gov\.br/i);
    const updatedRow = screen.getByText("aprovado@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Recusado")).toBeInTheDocument();
    expect(within(updatedRow!).getByRole("button", { name: /^aprovar$/i })).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button", { name: /^recusar$/i })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/3/reject",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("aprova Usuário já recusado via /approve e atualiza o selo para Aprovado com botão Recusar", async () => {
    const user = userEvent.setup();
    const fetchMock = mockAdminFetch((url, init) => {
      if (url === "/api/admin/users/4/approve" && init?.method === "POST") {
        return jsonResponse({ ...SAMPLE_USERS[3], status: "approved" });
      }
    });

    render(<AdminPanel />);

    const rejectedRow = (await screen.findByText("recusado@gov.br")).closest("tr");
    await user.click(within(rejectedRow!).getByRole("button", { name: /^aprovar$/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/recusado@gov\.br/i);
    const updatedRow = screen.getByText("recusado@gov.br").closest("tr");
    expect(within(updatedRow!).getByText("Aprovado")).toBeInTheDocument();
    expect(within(updatedRow!).getByRole("button", { name: /^recusar$/i })).toBeInTheDocument();
    expect(within(updatedRow!).queryByRole("button", { name: /^aprovar$/i })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/users/4/approve",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("exibe erro claro quando a API retorna 409 Conflict na transição de status", async () => {
    const user = userEvent.setup();
    mockAdminFetch((url, init) => {
      if (url === "/api/admin/users/4/approve" && init?.method === "POST") {
        return jsonResponse({ detail: "Este Usuário já está aprovado." }, 409);
      }
    });

    render(<AdminPanel />);

    const rejectedRow = (await screen.findByText("recusado@gov.br")).closest("tr");
    await user.click(within(rejectedRow!).getByRole("button", { name: /^aprovar$/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/este usuário já está aprovado/i);
    expect(within(rejectedRow!).getByText("Recusado")).toBeInTheDocument();
  });
});
