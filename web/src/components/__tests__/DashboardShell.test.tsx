import { render, screen } from "@testing-library/react";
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
});
