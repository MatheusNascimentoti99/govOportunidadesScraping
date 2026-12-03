import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SentNotificationsPanel } from "../SentNotificationsPanel";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SENT_AT_FORMATTER = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "short",
  timeStyle: "short",
});

const SAMPLE_NOTIFICATIONS = [
  {
    id: 2,
    edital_url: "https://oportunidades.sigepe.gov.br/oportunidades-portal/api/html/7415",
    sent_at: "2026-12-01T12:00:00Z",
    matched_interests: [
      {
        interest_id: 10,
        title: "Inteligência Artificial no Setor Público",
        status: "active",
        justification: "O Edital trata de IA aplicada à gestão pública.",
      },
      {
        interest_id: 11,
        title: "Infraestrutura e Saneamento",
        status: "paused",
        justification: "O Edital inclui obras de saneamento.",
      },
    ],
  },
  {
    id: 1,
    edital_url: "https://example.com/editais/sem-id-numerico",
    sent_at: "2026-11-30T09:30:00Z",
    matched_interests: [],
  },
  {
    id: 3,
    edital_url: "javascript:alert(1)",
    sent_at: "2026-11-29T08:00:00Z",
    matched_interests: [],
  },
] as const;

function mockFetch(body: unknown, status = 200) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    if (String(input) === "/api/notifications") {
      return jsonResponse(body, status);
    }
    throw new Error(`Chamada inesperada: ${String(input)}`);
  });
}

describe("SentNotificationsPanel — Histórico de Editais enviados", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lista as Notificações com data, link seguro do Edital, chips e fallback de Interesse removido", async () => {
    const fetchMock = mockFetch({ notifications: SAMPLE_NOTIFICATIONS, total: 3 });

    render(<SentNotificationsPanel />);

    expect(
      await screen.findByRole("heading", { name: /notificações enviadas/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /enviado em/i })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /edital/i })).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /interesses relacionados/i }),
    ).toBeInTheDocument();

    const firstRow = screen.getByText("Edital #7415").closest("tr");
    expect(firstRow).not.toBeNull();
    expect(
      within(firstRow!).getByText(
        SENT_AT_FORMATTER.format(new Date(SAMPLE_NOTIFICATIONS[0].sent_at)),
      ),
    ).toBeInTheDocument();

    const editalLink = within(firstRow!).getByRole("link", { name: "Edital #7415" });
    expect(editalLink).toHaveAttribute("href", SAMPLE_NOTIFICATIONS[0].edital_url);
    expect(editalLink).toHaveAttribute("target", "_blank");
    expect(editalLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(editalLink).toHaveAttribute("title", SAMPLE_NOTIFICATIONS[0].edital_url);

    expect(
      within(firstRow!).getByText("Inteligência Artificial no Setor Público"),
    ).toBeInTheDocument();
    expect(within(firstRow!).getByText("Ativo")).toBeInTheDocument();
    expect(within(firstRow!).getByText("Infraestrutura e Saneamento")).toBeInTheDocument();
    expect(within(firstRow!).getByText("Pausado")).toBeInTheDocument();

    const secondRow = screen.getByRole("link", {
      name: "https://example.com/editais/sem-id-numerico",
    }).closest("tr");
    expect(secondRow).not.toBeNull();
    expect(within(secondRow!).getByText("Interesse removido")).toBeInTheDocument();

    expect(screen.queryByRole("link", { name: "javascript:alert(1)" })).not.toBeInTheDocument();
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/notifications",
      expect.objectContaining({ method: "GET", credentials: "include" }),
    );
  });

  it("exibe estado vazio quando o Usuário nunca recebeu notificações", async () => {
    mockFetch({ notifications: [], total: 0 });

    render(<SentNotificationsPanel />);

    expect(await screen.findByText(/nenhuma notificação enviada/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("exibe a mensagem de erro devolvida pela API", async () => {
    mockFetch({ detail: "Banco de dados indisponível." }, 503);

    render(<SentNotificationsPanel />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Banco de dados indisponível.");
    expect(screen.queryByText(/nenhuma notificação enviada/i)).not.toBeInTheDocument();
  });
});
