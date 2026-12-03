import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

    const relatedInterestsList = within(firstRow!).getByRole("list", {
      name: "Interesses relacionados",
    });
    expect(
      within(relatedInterestsList).getByText("Inteligência Artificial no Setor Público"),
    ).toBeInTheDocument();
    expect(within(relatedInterestsList).getByText("Ativo")).toBeInTheDocument();
    expect(
      within(relatedInterestsList).getByText("Infraestrutura e Saneamento"),
    ).toBeInTheDocument();
    expect(within(relatedInterestsList).getByText("Pausado")).toBeInTheDocument();

    const secondRow = screen.getByRole("link", {
      name: "https://example.com/editais/sem-id-numerico",
    }).closest("tr");
    expect(secondRow).not.toBeNull();
    expect(within(secondRow!).getByText("Interesse removido")).toBeInTheDocument();
    expect(within(secondRow!).queryByText(/ver justificativas/i)).not.toBeInTheDocument();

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

  it("exibe disclosure fechado por padrão e lista múltiplos Interesses com justificativas ao abrir", async () => {
    mockFetch({ notifications: SAMPLE_NOTIFICATIONS, total: 3 });
    const user = userEvent.setup();

    render(<SentNotificationsPanel />);

    const firstRow = (await screen.findByText("Edital #7415")).closest("tr");
    expect(firstRow).not.toBeNull();

    const summary = within(firstRow!).getByText("Ver justificativas (2)");
    expect(summary.tagName).toBe("SUMMARY");
    expect(summary).toBeVisible();

    const details = summary.closest("details");
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute("open");

    expect(
      within(firstRow!).getByText("O Edital trata de IA aplicada à gestão pública."),
    ).not.toBeVisible();
    expect(within(firstRow!).getByText("O Edital inclui obras de saneamento.")).not.toBeVisible();

    const secondRow = screen.getByRole("link", {
      name: "https://example.com/editais/sem-id-numerico",
    }).closest("tr");
    expect(secondRow).not.toBeNull();
    expect(within(secondRow!).queryByText(/ver justificativas/i)).not.toBeInTheDocument();

    await user.click(summary);
    expect(details).toHaveAttribute("open");

    const justificationsList = within(firstRow!).getByRole("list", {
      name: "Justificativas da Inteligência Artificial",
    });
    expect(justificationsList).toBeVisible();
    expect(
      within(justificationsList).getByText("Inteligência Artificial no Setor Público"),
    ).toBeVisible();
    expect(
      within(justificationsList).getByText("O Edital trata de IA aplicada à gestão pública."),
    ).toBeVisible();
    expect(within(justificationsList).getByText("Infraestrutura e Saneamento")).toBeVisible();
    expect(
      within(justificationsList).getByText("O Edital inclui obras de saneamento."),
    ).toBeVisible();

    await user.click(summary);
    expect(details).not.toHaveAttribute("open");
    expect(
      within(firstRow!).getByText("O Edital trata de IA aplicada à gestão pública."),
    ).not.toBeVisible();
    expect(within(firstRow!).getByText("O Edital inclui obras de saneamento.")).not.toBeVisible();
  });

  it("exibe texto atenuado quando a justificativa está vazia ou em branco", async () => {
    mockFetch({
      notifications: [
        {
          id: 9,
          edital_url: "https://oportunidades.sigepe.gov.br/oportunidades-portal/api/html/8801",
          sent_at: "2026-12-02T10:00:00Z",
          matched_interests: [
            {
              interest_id: 21,
              title: "Dados Abertos",
              status: "active",
              justification: "",
            },
            {
              interest_id: 22,
              title: "Governo Digital",
              status: "paused",
              justification: "   ",
            },
          ],
        },
      ],
      total: 1,
    });
    const user = userEvent.setup();

    render(<SentNotificationsPanel />);

    const row = (await screen.findByText("Edital #8801")).closest("tr");
    expect(row).not.toBeNull();

    const summary = within(row!).getByText("Ver justificativas (2)");
    await user.click(summary);

    const justificationsList = within(row!).getByRole("list", {
      name: "Justificativas da Inteligência Artificial",
    });
    expect(within(justificationsList).getByText("Dados Abertos")).toBeVisible();
    expect(within(justificationsList).getByText("Governo Digital")).toBeVisible();

    const emptyFallbacks = within(justificationsList).getAllByText(
      "Sem justificativa registrada.",
    );
    expect(emptyFallbacks).toHaveLength(2);
    for (const fallback of emptyFallbacks) {
      expect(fallback).toBeVisible();
      expect(fallback).toHaveClass("muted-action");
    }
  });

  it("funciona por teclado (Tab, Enter e Espaço) sem acionar ou navegar pelo link do Edital", async () => {
    mockFetch({ notifications: [SAMPLE_NOTIFICATIONS[0]], total: 1 });
    const user = userEvent.setup();

    render(<SentNotificationsPanel />);

    const editalLink = await screen.findByRole("link", { name: "Edital #7415" });
    const row = editalLink.closest("tr");
    expect(row).not.toBeNull();

    const summary = within(row!).getByText("Ver justificativas (2)");
    const details = summary.closest("details");
    expect(details).not.toBeNull();

    const editalClickSpy = vi.fn((event: Event) => event.preventDefault());
    editalLink.addEventListener("click", editalClickSpy);
    const initialHref = window.location.href;

    await user.tab();
    expect(editalLink).toHaveFocus();

    await user.tab();
    expect(summary).toHaveFocus();

    await user.keyboard("{Enter}");
    expect(details).toHaveAttribute("open");
    expect(
      within(row!).getByText("O Edital trata de IA aplicada à gestão pública."),
    ).toBeVisible();

    await user.keyboard(" ");
    expect(details).not.toHaveAttribute("open");
    expect(
      within(row!).getByText("O Edital trata de IA aplicada à gestão pública."),
    ).not.toBeVisible();

    await user.click(summary);
    expect(details).toHaveAttribute("open");
    expect(editalClickSpy).not.toHaveBeenCalled();
    expect(window.location.href).toBe(initialHref);
  });
});
