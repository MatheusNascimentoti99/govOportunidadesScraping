import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardShell } from "../DashboardShell";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("DashboardShell — Notificações enviadas", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renderiza a seção de Notificações enviadas logo abaixo de Seus Interesses", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/interests") {
        return jsonResponse({ interests: [], total: 0 });
      }
      if (url === "/api/notifications?limit=20&offset=0") {
        return jsonResponse({ notifications: [], total: 0, limit: 20, offset: 0 });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(
      <DashboardShell
        user={{ id: 2, email: "pesquisadora@gov.br", role: "user", status: "approved" }}
        submitting={false}
        errorMessage={null}
        onLogout={() => undefined}
      />,
    );

    const interestsHeading = await screen.findByRole("heading", { name: /seus interesses/i });
    const notificationsHeading = await screen.findByRole("heading", {
      name: /notificações enviadas/i,
    });

    expect(
      interestsHeading.compareDocumentPosition(notificationsHeading) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("refaz o histórico de Editais enviados após mutação bem-sucedida no painel de Interesses", async () => {
    const user = userEvent.setup();
    const notificationsUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.startsWith("/api/notifications")) {
        notificationsUrls.push(url);
        return jsonResponse({ notifications: [], total: 0, limit: 20, offset: 0 });
      }
      const method = init?.method ?? "GET";
      if (url === "/api/interests") {
        if (method === "GET") {
          return jsonResponse({ interests: [], total: 0 });
        }
        if (method === "POST") {
          return jsonResponse(
            {
              id: 10,
              title: "Segurança Cibernética",
              description: "Editais de defesa cibernética e proteção de dados.",
              triage_terms: [],
              status: "active",
              created_at: "2026-12-02T12:00:00Z",
              updated_at: "2026-12-02T12:00:00Z",
            },
            201,
          );
        }
        throw new Error(`Chamada inesperada: ${url}`);
      }
      if (url === "/api/interests/1" && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(
      <DashboardShell
        user={{ id: 2, email: "pesquisadora@gov.br", role: "user", status: "approved" }}
        submitting={false}
        errorMessage={null}
        onLogout={() => undefined}
      />,
    );

    await screen.findByText(/nenhum interesse cadastrado/i);

    // Cria um Interesse e, após a mutação bem-sucedida, o histórico deve ser refrescado.
    await user.click(screen.getByRole("button", { name: /criar meu primeiro interesse/i }));
    await user.type(screen.getByLabelText(/título/i), "Segurança Cibernética");
    await user.type(
      screen.getByLabelText(/descrição/i),
      "Editais de defesa cibernética e proteção de dados.",
    );
    await user.click(screen.getByRole("button", { name: /criar interesse/i }));

    await screen.findByText("Segurança Cibernética");

    await waitFor(() => {
      expect(notificationsUrls.filter((url) => url.startsWith("/api/notifications")).length).toBe(2);
    });
  });
});
