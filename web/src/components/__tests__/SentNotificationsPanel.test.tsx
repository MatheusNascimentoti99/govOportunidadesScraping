import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SentNotification } from "@/lib/notifications-api";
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

function makeNotifications(count: number): SentNotification[] {
  return Array.from({ length: count }, (_, idx) => {
    const number = count - idx;
    const sentAt = new Date(Date.UTC(2026, 11, 1, 12, 0) - idx * 60_000).toISOString();
    return {
      id: number,
      edital_url: `https://oportunidades.sigepe.gov.br/oportunidades-portal/api/html/${7000 + number}`,
      sent_at: sentAt,
      matched_interests: [
        {
          interest_id: 1,
          title: "IA no Setor Público",
          status: "active",
          justification: `Justificativa do edital ${7000 + number}.`,
        },
      ],
    };
  });
}

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function mockFetch(body: unknown, status = 200) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    if (String(input) === "/api/notifications?limit=20&offset=0") {
      return jsonResponse(body, status);
    }
    throw new Error(`Chamada inesperada: ${String(input)}`);
  });
}

describe("SentNotificationsPanel — Histórico de Editais enviados", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lista as Notificações com data, link seguro do Edital, chips, resumo e botões desabilitados", async () => {
    const fetchMock = mockFetch({
      notifications: SAMPLE_NOTIFICATIONS,
      total: 3,
      limit: 20,
      offset: 0,
    });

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

    expect(screen.getByText("Exibindo 1–3 de 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeDisabled();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/notifications?limit=20&offset=0",
      expect.objectContaining({
        method: "GET",
        credentials: "include",
        signal: expect.any(AbortSignal),
      }),
    );
  });

  it("exibe estado vazio sem paginação quando o Usuário nunca recebeu notificações", async () => {
    mockFetch({ notifications: [], total: 0, limit: 20, offset: 0 });

    render(<SentNotificationsPanel />);

    expect(await screen.findByText(/nenhuma notificação enviada/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: /paginação/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^anterior$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^próxima$/i })).not.toBeInTheDocument();
  });

  it("exibe a mensagem de erro devolvida pela API e permite tentar novamente", async () => {
    const user = userEvent.setup();
    let attempt = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) !== "/api/notifications?limit=20&offset=0") {
        throw new Error(`Chamada inesperada: ${String(input)}`);
      }
      attempt += 1;
      if (attempt === 1) {
        return jsonResponse({ detail: "Banco de dados indisponível." }, 503);
      }
      return jsonResponse({
        notifications: SAMPLE_NOTIFICATIONS,
        total: 3,
        limit: 20,
        offset: 0,
      });
    });

    render(<SentNotificationsPanel />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Banco de dados indisponível.");
    expect(screen.queryByText(/nenhuma notificação enviada/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/exibindo/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /tentar novamente/i }));

    expect(await screen.findByText("Edital #7415")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–3 de 3")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("navega entre páginas buscando apenas a página solicitada e respeita limites", async () => {
    const user = userEvent.setup();
    const allItems = makeNotifications(45);
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      const parsed = new URL(url, "http://localhost");
      const limit = Number(parsed.searchParams.get("limit"));
      const offset = Number(parsed.searchParams.get("offset"));
      return jsonResponse({
        notifications: allItems.slice(offset, offset + limit),
        total: allItems.length,
        limit,
        offset,
      });
    });

    render(<SentNotificationsPanel />);

    // Página 1 (1-20 de 45)
    expect(await screen.findByText("Edital #7045")).toBeInTheDocument();
    expect(screen.getByText("Edital #7026")).toBeInTheDocument();
    expect(screen.queryByText("Edital #7025")).not.toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–20 de 45")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeEnabled();

    // Página 2 (21-40 de 45)
    await user.click(screen.getByRole("button", { name: /^próxima$/i }));
    expect(await screen.findByText("Edital #7025")).toBeInTheDocument();
    expect(screen.getByText("Edital #7006")).toBeInTheDocument();
    expect(screen.queryByText("Edital #7045")).not.toBeInTheDocument();
    expect(screen.queryByText("Edital #7005")).not.toBeInTheDocument();
    expect(screen.getByText("Exibindo 21–40 de 45")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeEnabled();

    // Página 3 (41-45 de 45)
    await user.click(screen.getByRole("button", { name: /^próxima$/i }));
    expect(await screen.findByText("Edital #7005")).toBeInTheDocument();
    expect(screen.getByText("Edital #7001")).toBeInTheDocument();
    expect(screen.queryByText("Edital #7025")).not.toBeInTheDocument();
    expect(screen.getByText("Exibindo 41–45 de 45")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeDisabled();

    // Volta para Página 2
    await user.click(screen.getByRole("button", { name: /^anterior$/i }));
    expect(await screen.findByText("Edital #7025")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 21–40 de 45")).toBeInTheDocument();

    // Volta para Página 1
    await user.click(screen.getByRole("button", { name: /^anterior$/i }));
    expect(await screen.findByText("Edital #7045")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–20 de 45")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeEnabled();

    expect(requestedUrls).toEqual([
      "/api/notifications?limit=20&offset=0",
      "/api/notifications?limit=20&offset=20",
      "/api/notifications?limit=20&offset=40",
      "/api/notifications?limit=20&offset=20",
      "/api/notifications?limit=20&offset=0",
    ]);
  });

  it("desabilita Anterior e Próxima quando o total coincide exatamente com o tamanho da página", async () => {
    const items = makeNotifications(20);
    mockFetch({ notifications: items, total: 20, limit: 20, offset: 0 });

    render(<SentNotificationsPanel />);

    expect(await screen.findByText("Exibindo 1–20 de 20")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeDisabled();
  });

  it("preserva o estado de carregamento ao trocar de página", async () => {
    const user = userEvent.setup();
    const allItems = makeNotifications(25);
    const secondPageDeferred = createDeferred<Response>();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/notifications?limit=20&offset=0") {
        return jsonResponse({
          notifications: allItems.slice(0, 20),
          total: 25,
          limit: 20,
          offset: 0,
        });
      }
      if (url === "/api/notifications?limit=20&offset=20") {
        return secondPageDeferred.promise;
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<SentNotificationsPanel />);

    expect(await screen.findByText("Exibindo 1–20 de 25")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^próxima$/i }));

    expect(screen.getByText(/carregando notificações enviadas/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByText("Exibindo 1–20 de 25")).not.toBeInTheDocument();

    secondPageDeferred.resolve(
      jsonResponse({
        notifications: allItems.slice(20, 25),
        total: 25,
        limit: 20,
        offset: 20,
      }),
    );

    expect(await screen.findByText("Edital #7005")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 21–25 de 25")).toBeInTheDocument();
    expect(screen.queryByText(/carregando notificações enviadas/i)).not.toBeInTheDocument();
  });

  it("preserva o estado de erro ao trocar de página e permite tentar novamente ou voltar", async () => {
    const user = userEvent.setup();
    const allItems = makeNotifications(25);
    let pageTwoCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/notifications?limit=20&offset=0") {
        return jsonResponse({
          notifications: allItems.slice(0, 20),
          total: 25,
          limit: 20,
          offset: 0,
        });
      }
      if (url === "/api/notifications?limit=20&offset=20") {
        pageTwoCalls += 1;
        if (pageTwoCalls === 1 || pageTwoCalls === 3) {
          return jsonResponse({ detail: "Erro temporário ao buscar página 2." }, 503);
        }
        return jsonResponse({
          notifications: allItems.slice(20, 25),
          total: 25,
          limit: 20,
          offset: 20,
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<SentNotificationsPanel />);

    expect(await screen.findByText("Exibindo 1–20 de 25")).toBeInTheDocument();

    // Vai para página 2 -> erro 503 sem manter tabela antiga
    await user.click(screen.getByRole("button", { name: /^próxima$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Erro temporário ao buscar página 2.",
    );
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByText(/exibindo/i)).not.toBeInTheDocument();

    // Tentar novamente na página 2 -> recupera página 2
    await user.click(screen.getByRole("button", { name: /tentar novamente/i }));
    expect(await screen.findByText("Edital #7005")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 21–25 de 25")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // Volta para página 1, tenta página 2 com novo erro, e usa Anterior para voltar à página 1
    await user.click(screen.getByRole("button", { name: /^anterior$/i }));
    expect(await screen.findByText("Exibindo 1–20 de 25")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^próxima$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Erro temporário ao buscar página 2.",
    );

    await user.click(screen.getByRole("button", { name: /^anterior$/i }));
    expect(await screen.findByText("Edital #7025")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–20 de 25")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("lida com página vazia após o fim dos registros sem intervalo quebrado", async () => {
    const user = userEvent.setup();
    const allItems = makeNotifications(20);

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/notifications?limit=20&offset=0") {
        return jsonResponse({
          notifications: allItems,
          total: 25,
          limit: 20,
          offset: 0,
        });
      }
      if (url === "/api/notifications?limit=20&offset=20") {
        return jsonResponse({
          notifications: [],
          total: 20,
          limit: 20,
          offset: 20,
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<SentNotificationsPanel />);

    expect(await screen.findByText("Exibindo 1–20 de 25")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^próxima$/i }));

    expect(await screen.findByText(/nenhum edital nesta página/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByText("Exibindo 0 de 20")).toBeInTheDocument();
    expect(screen.queryByText(/21–20/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^anterior$/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^próxima$/i })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /^anterior$/i }));
    expect(await screen.findByText("Exibindo 1–20 de 25")).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("exibe disclosure fechado por padrão e lista múltiplos Interesses com justificativas ao abrir", async () => {
    mockFetch({
      notifications: SAMPLE_NOTIFICATIONS,
      total: 3,
      limit: 20,
      offset: 0,
    });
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
      limit: 20,
      offset: 0,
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
    mockFetch({
      notifications: [SAMPLE_NOTIFICATIONS[0]],
      total: 1,
      limit: 20,
      offset: 0,
    });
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

describe("SentNotificationsPanel — Sincronização do histórico com alterações de Interesses", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("refaz a busca da página atual do histórico quando um refresh é sinalizado", async () => {
    const user = userEvent.setup();
    const allItems = makeNotifications(45);
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      const parsed = new URL(url, "http://localhost");
      const limit = Number(parsed.searchParams.get("limit"));
      const offset = Number(parsed.searchParams.get("offset"));
      return jsonResponse({
        notifications: allItems.slice(offset, offset + limit),
        total: allItems.length,
        limit,
        offset,
      });
    });

    const view = render(<SentNotificationsPanel refreshKey={0} />);

    expect(await screen.findByText("Exibindo 1–20 de 45")).toBeInTheDocument();

    // Navega para a página 2 antes de sinalizar o refresh.
    await user.click(screen.getByRole("button", { name: /^próxima$/i }));
    expect(await screen.findByText("Exibindo 21–40 de 45")).toBeInTheDocument();

    view.rerender(<SentNotificationsPanel refreshKey={1} />);

    // O refresh deve refazer a busca na página atual (offset 20), não na página 0.
    expect(await screen.findByText("Exibindo 21–40 de 45")).toBeInTheDocument();
    expect(requestedUrls).toEqual([
      "/api/notifications?limit=20&offset=0",
      "/api/notifications?limit=20&offset=20",
      "/api/notifications?limit=20&offset=20",
    ]);
  });

  it("recua para a página anterior quando a página atual fica vazia após o refresh", async () => {
    const user = userEvent.setup();
    const allItems = makeNotifications(45);
    const requestedUrls: string[] = [];
    let emptyForOffset: number | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      requestedUrls.push(url);
      const parsed = new URL(url, "http://localhost");
      const limit = Number(parsed.searchParams.get("limit"));
      const offset = Number(parsed.searchParams.get("offset"));
      const shouldBeEmpty = emptyForOffset === offset;
      if (shouldBeEmpty) {
        emptyForOffset = null;
      }
      return jsonResponse({
        notifications: shouldBeEmpty ? [] : allItems.slice(offset, offset + limit),
        total: allItems.length,
        limit,
        offset,
      });
    });

    const view = render(<SentNotificationsPanel refreshKey={0} />);

    expect(await screen.findByText("Exibindo 1–20 de 45")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^próxima$/i }));
    expect(await screen.findByText("Exibindo 21–40 de 45")).toBeInTheDocument();

    // Refresh sinalizado (ex.: após mutação de Interesse) e o backend responde vazio.
    emptyForOffset = 20;
    view.rerender(<SentNotificationsPanel refreshKey={1} />);

    // A página atual ficou vazia: o histórico deve recuar para a página anterior.
    expect(await screen.findByText("Exibindo 1–20 de 45")).toBeInTheDocument();
    expect(requestedUrls).toEqual([
      "/api/notifications?limit=20&offset=0",
      "/api/notifications?limit=20&offset=20",
      "/api/notifications?limit=20&offset=20",
      "/api/notifications?limit=20&offset=0",
    ]);
  });

  it("mantém a lista exibida e mostra erro não bloqueante quando o refresh falha", async () => {
    let refreshAttempts = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (String(input) === "/api/notifications?limit=20&offset=0") {
        refreshAttempts += 1;
        if (refreshAttempts > 1) {
          return jsonResponse({ detail: "Falha temporária ao atualizar o histórico." }, 503);
        }
        return jsonResponse({
          notifications: SAMPLE_NOTIFICATIONS,
          total: 3,
          limit: 20,
          offset: 0,
        });
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    const view = render(<SentNotificationsPanel refreshKey={0} />);

    expect(await screen.findByText("Edital #7415")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–3 de 3")).toBeInTheDocument();

    view.rerender(<SentNotificationsPanel refreshKey={1} />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/falha temporária/i);
    expect(screen.getByText("Edital #7415")).toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–3 de 3")).toBeInTheDocument();
    expect(screen.queryByText(/carregando notificações enviadas/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /tentar novamente/i })).toBeInTheDocument();
  });

  it("limpa o erro exibido quando um refresh posterior é bem-sucedido", async () => {
    let refreshAttempts = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (String(input) === "/api/notifications?limit=20&offset=0") {
        refreshAttempts += 1;
        if (refreshAttempts === 2) {
          return jsonResponse({ detail: "Falha temporária ao atualizar o histórico." }, 503);
        }
        return jsonResponse({
          notifications: SAMPLE_NOTIFICATIONS,
          total: 3,
          limit: 20,
          offset: 0,
        });
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    const view = render(<SentNotificationsPanel refreshKey={0} />);

    expect(await screen.findByText("Edital #7415")).toBeInTheDocument();

    view.rerender(<SentNotificationsPanel refreshKey={1} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/falha temporária/i);

    view.rerender(<SentNotificationsPanel refreshKey={2} />);

    expect(await screen.findByText("Edital #7415")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("Exibindo 1–3 de 3")).toBeInTheDocument();
  });
});
