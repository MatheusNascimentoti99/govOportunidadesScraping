import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Interest } from "@/lib/interests-api";
import { InterestsPanel } from "../InterestsPanel";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SAMPLE_INTERESTS: Interest[] = [
  {
    id: 1,
    title: "Inteligência Artificial no Setor Público",
    description: "Editais de pesquisa em IA aplicada à gestão governamental.",
    triage_terms: ["inteligência artificial", "machine learning"],
    status: "active",
    created_at: "2026-12-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
  },
  {
    id: 2,
    title: "Infraestrutura e Saneamento",
    description: "Oportunidades para obras públicas e saneamento básico.",
    triage_terms: [],
    status: "paused",
    created_at: "2026-12-01T11:00:00Z",
    updated_at: "2026-12-01T11:30:00Z",
  },
];

describe("InterestsPanel — Listagem e criação de Interesses", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("exibe os próprios Interesses do Usuário com indicação clara de status Ativo e Pausado", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/interests") {
        return jsonResponse({ interests: SAMPLE_INTERESTS, total: 2 });
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(<InterestsPanel />);

    const activeCard = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    );
    expect(activeCard).not.toBeNull();
    expect(within(activeCard!).getByText("Ativo")).toBeInTheDocument();
    expect(
      within(activeCard!).getByText("Editais de pesquisa em IA aplicada à gestão governamental."),
    ).toBeInTheDocument();
    expect(within(activeCard!).getByText("inteligência artificial")).toBeInTheDocument();
    expect(within(activeCard!).getByText("machine learning")).toBeInTheDocument();

    const pausedCard = screen.getByText("Infraestrutura e Saneamento").closest("article");
    expect(pausedCard).not.toBeNull();
    expect(within(pausedCard!).getByText("Pausado")).toBeInTheDocument();
    expect(within(pausedCard!).getByText(/nenhum termo de triagem/i)).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/interests",
      expect.objectContaining({ method: "GET", credentials: "include" }),
    );
  });

  it("cria Interesse com termos de triagem preenchidos e sem botão de sugestão de termos", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [], total: 0 });
      }
      if (url === "/api/interests" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({
          title: "Segurança Cibernética",
          description: "Editais de defesa cibernética e proteção de dados.",
          triage_terms: ["cibersegurança", "lgpd"],
        });
        return jsonResponse(
          {
            id: 10,
            title: body.title,
            description: body.description,
            triage_terms: body.triage_terms,
            status: "active",
            created_at: "2026-12-02T12:00:00Z",
            updated_at: "2026-12-02T12:00:00Z",
          },
          201,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    expect(await screen.findByText(/nenhum interesse cadastrado/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /criar meu primeiro interesse/i }));

    // Garante ausência de botão ou fluxo interativo de sugestão de termos
    expect(screen.queryByRole("button", { name: /sugerir/i })).not.toBeInTheDocument();

    await user.type(screen.getByLabelText(/título/i), "Segurança Cibernética");
    await user.type(
      screen.getByLabelText(/descrição/i),
      "Editais de defesa cibernética e proteção de dados.",
    );
    await user.type(screen.getByLabelText(/termos de triagem/i), "cibersegurança, lgpd");
    await user.click(screen.getByRole("button", { name: /criar interesse/i }));

    expect(await screen.findByText("Segurança Cibernética")).toBeInTheDocument();
    expect(screen.getByText("cibersegurança")).toBeInTheDocument();
    expect(screen.getByText("lgpd")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/criado com sucesso/i);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/interests",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });

  it("gera e exibe termos de triagem automaticamente ao criar Interesse com campo em branco", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [], total: 0 });
      }
      if (url === "/api/interests" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({
          title: "Políticas Educacionais",
          description: "Editais de pesquisa em educação básica e superior.",
          triage_terms: [],
        });
        return jsonResponse(
          {
            id: 11,
            title: body.title,
            description: body.description,
            triage_terms: ["educação básica", "ensino superior", "políticas educacionais"],
            status: "active",
            created_at: "2026-12-02T12:05:00Z",
            updated_at: "2026-12-02T12:05:00Z",
          },
          201,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    await user.click(await screen.findByRole("button", { name: /criar meu primeiro interesse/i }));
    expect(screen.queryByRole("button", { name: /sugerir/i })).not.toBeInTheDocument();
    expect(screen.getByText(/geração automática ao salvar/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/título/i), "Políticas Educacionais");
    await user.type(
      screen.getByLabelText(/descrição/i),
      "Editais de pesquisa em educação básica e superior.",
    );
    await user.click(screen.getByRole("button", { name: /criar interesse/i }));

    const createdCard = (await screen.findByText("Políticas Educacionais")).closest("article")!;
    expect(within(createdCard).getByText("educação básica")).toBeInTheDocument();
    expect(within(createdCard).getByText("ensino superior")).toBeInTheDocument();
    expect(within(createdCard).getByText("políticas educacionais")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/criado com sucesso/i);
  });

  it("exibe alerta e mantém formulário aberto quando a geração automática falha ao criar (502)", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests" && init?.method === "POST") {
        return jsonResponse(
          {
            detail:
              "Não foi possível gerar os termos de triagem automaticamente no momento. Tente novamente ou informe os termos manualmente.",
          },
          502,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    await screen.findByText("Inteligência Artificial no Setor Público");
    await user.click(screen.getByRole("button", { name: /novo interesse/i }));
    await user.type(screen.getByLabelText(/título/i), "Saúde Digital");
    await user.type(
      screen.getByLabelText(/descrição/i),
      "Editais para prontuário eletrônico e telemedicina.",
    );
    await user.click(screen.getByRole("button", { name: /criar interesse/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/não foi possível gerar os termos de triagem/i);
    expect(screen.getByRole("form", { name: /formulário de interesse/i })).toBeInTheDocument();
    expect(screen.getByText("Inteligência Artificial no Setor Público")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Saúde Digital" })).not.toBeInTheDocument();
  });

  it("exibe alerta claro quando o carregamento dos Interesses falha", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/interests") {
        return jsonResponse({ detail: "Serviço temporariamente indisponível." }, 503);
      }
      throw new Error(`Chamada inesperada: ${String(input)}`);
    });

    render(<InterestsPanel />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/serviço temporariamente indisponível/i);
  });
});

describe("InterestsPanel — Edição de Interesse", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("permite editar título, descrição e termos de triagem de um Interesse existente", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1" && init?.method === "PUT") {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({
          title: "IA e Dados Governamentais",
          description: "Editais de IA, ciência de dados e governança digital.",
          triage_terms: ["ia", "governança digital"],
        });
        return jsonResponse({
          ...SAMPLE_INTERESTS[0],
          ...body,
          updated_at: "2026-12-02T14:00:00Z",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /editar/i }));

    expect(screen.queryByRole("button", { name: /sugerir/i })).not.toBeInTheDocument();

    const titleInput = screen.getByLabelText(/título/i);
    const descInput = screen.getByLabelText(/descrição/i);
    const termsInput = screen.getByLabelText(/termos de triagem/i);

    expect(titleInput).toHaveValue("Inteligência Artificial no Setor Público");
    expect(descInput).toHaveValue("Editais de pesquisa em IA aplicada à gestão governamental.");
    expect(termsInput).toHaveValue("inteligência artificial, machine learning");

    await user.clear(titleInput);
    await user.type(titleInput, "IA e Dados Governamentais");
    await user.clear(descInput);
    await user.type(descInput, "Editais de IA, ciência de dados e governança digital.");
    await user.clear(termsInput);
    await user.type(termsInput, "ia, governança digital");
    await user.click(screen.getByRole("button", { name: /salvar alterações/i }));

    expect(await screen.findByText("IA e Dados Governamentais")).toBeInTheDocument();
    expect(screen.getByText("governança digital")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/atualizado com sucesso/i);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/interests/1",
      expect.objectContaining({ method: "PUT", credentials: "include" }),
    );
  });

  it("gera e exibe novos termos de triagem ao limpar o campo na edição de um Interesse", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1" && init?.method === "PUT") {
        const body = JSON.parse(String(init.body));
        expect(body).toEqual({
          title: SAMPLE_INTERESTS[0].title,
          description: SAMPLE_INTERESTS[0].description,
          triage_terms: [],
        });
        return jsonResponse({
          ...SAMPLE_INTERESTS[0],
          triage_terms: ["ia generativa", "setor público", "ciência de dados"],
          updated_at: "2026-12-02T14:05:00Z",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /editar/i }));

    const termsInput = screen.getByLabelText(/termos de triagem/i);
    await user.clear(termsInput);
    await user.click(screen.getByRole("button", { name: /salvar alterações/i }));

    const updatedCard = (
      await screen.findByText("Inteligência Artificial no Setor Público")
    ).closest("article")!;
    expect(within(updatedCard).getByText("ia generativa")).toBeInTheDocument();
    expect(within(updatedCard).getByText("setor público")).toBeInTheDocument();
    expect(within(updatedCard).getByText("ciência de dados")).toBeInTheDocument();
    expect(within(updatedCard).queryByText("machine learning")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/atualizado com sucesso/i);
  });

  it("exibe alerta e preserva Interesse existente quando a edição falha com 503", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1" && init?.method === "PUT") {
        return jsonResponse(
          {
            detail:
              "Serviço de geração automática de termos de triagem indisponível no momento.",
          },
          503,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /editar/i }));

    await user.clear(screen.getByLabelText(/termos de triagem/i));
    await user.click(screen.getByRole("button", { name: /salvar alterações/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/indisponível no momento/i);
    expect(screen.getByRole("form", { name: /formulário de interesse/i })).toBeInTheDocument();
    expect(within(card).getByText("inteligência artificial")).toBeInTheDocument();
    expect(within(card).getByText("machine learning")).toBeInTheDocument();
  });
});

describe("InterestsPanel — Pausa e reativação de Interesse", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("permite pausar um Interesse ativo e reativá-lo sem perder os dados cadastrados", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1/pause" && init?.method === "POST") {
        return jsonResponse({
          ...SAMPLE_INTERESTS[0],
          status: "paused",
          updated_at: "2026-12-02T14:10:00Z",
        });
      }
      if (url === "/api/interests/1/reactivate" && init?.method === "POST") {
        return jsonResponse({
          ...SAMPLE_INTERESTS[0],
          status: "active",
          updated_at: "2026-12-02T14:20:00Z",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    expect(within(card).getByText("Ativo")).toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: /^pausar$/i }));

    expect(await within(card).findByText("Pausado")).toBeInTheDocument();
    expect(
      within(card).getByText("Editais de pesquisa em IA aplicada à gestão governamental."),
    ).toBeInTheDocument();
    expect(within(card).getByText("inteligência artificial")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/pausado com sucesso/i);

    await user.click(within(card).getByRole("button", { name: /^reativar$/i }));

    expect(await within(card).findByText("Ativo")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/reativado com sucesso/i);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/interests/1/pause",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/interests/1/reactivate",
      expect.objectContaining({ method: "POST", credentials: "include" }),
    );
  });
});

describe("InterestsPanel — Exclusão permanente de Interesse", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("permite cancelar e confirmar a exclusão permanente de um Interesse", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: SAMPLE_INTERESTS, total: 2 });
      }
      if (url === "/api/interests/1" && init?.method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;

    // Primeiro clica em Excluir e cancela: não chama DELETE
    await user.click(within(card).getByRole("button", { name: /^excluir$/i }));
    await user.click(within(card).getByRole("button", { name: /^cancelar$/i }));
    expect(fetchMock).not.toHaveBeenCalledWith(
      "/api/interests/1",
      expect.objectContaining({ method: "DELETE" }),
    );

    // Agora confirma a exclusão permanente
    await user.click(within(card).getByRole("button", { name: /^excluir$/i }));
    await user.click(within(card).getByRole("button", { name: /confirmar exclusão/i }));

    expect(
      await screen.findByRole("status"),
    ).toHaveTextContent(/excluído com sucesso/i);
    expect(
      screen.queryByText("Inteligência Artificial no Setor Público"),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Infraestrutura e Saneamento")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/interests/1",
      expect.objectContaining({ method: "DELETE", credentials: "include" }),
    );
  });

  it("exibe alerta claro se a exclusão falhar na API", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1" && init?.method === "DELETE") {
        return jsonResponse({ detail: "Interesse não encontrado." }, 404);
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /^excluir$/i }));
    await user.click(within(card).getByRole("button", { name: /confirmar exclusão/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/interesse não encontrado/i);
    expect(screen.getByText("Inteligência Artificial no Setor Público")).toBeInTheDocument();
  });
});

describe("InterestsPanel — Sinalização de refresh do histórico após mutações", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sinaliza o refresh do histórico após criar Interesse com sucesso", async () => {
    const user = userEvent.setup();
    const onMutated = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [], total: 0 });
      }
      if (url === "/api/interests" && init?.method === "POST") {
        return jsonResponse(
          {
            id: 10,
            title: "Segurança Cibernética",
            description: "Editais de defesa cibernética e proteção de dados.",
            triage_terms: ["cibersegurança", "lgpd"],
            status: "active",
            created_at: "2026-12-02T12:00:00Z",
            updated_at: "2026-12-02T12:00:00Z",
          },
          201,
        );
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel onMutated={onMutated} />);

    await user.click(await screen.findByRole("button", { name: /criar meu primeiro interesse/i }));
    await user.type(screen.getByLabelText(/título/i), "Segurança Cibernética");
    await user.type(
      screen.getByLabelText(/descrição/i),
      "Editais de defesa cibernética e proteção de dados.",
    );
    await user.click(screen.getByRole("button", { name: /criar interesse/i }));

    expect(await screen.findByText("Segurança Cibernética")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/criado com sucesso/i);
    expect(onMutated).toHaveBeenCalledTimes(1);
  });

  it("sinaliza o refresh do histórico após atualizar Interesse com sucesso", async () => {
    const user = userEvent.setup();
    const onMutated = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1" && init?.method === "PUT") {
        return jsonResponse({
          ...SAMPLE_INTERESTS[0],
          title: "IA e Dados Governamentais",
          description: "Editais de IA, ciência de dados e governança digital.",
          triage_terms: ["ia", "governança digital"],
          updated_at: "2026-12-02T14:00:00Z",
        });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel onMutated={onMutated} />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /editar/i }));

    await user.clear(screen.getByLabelText(/título/i));
    await user.type(screen.getByLabelText(/título/i), "IA e Dados Governamentais");
    await user.click(screen.getByRole("button", { name: /salvar alterações/i }));

    expect(await screen.findByText("IA e Dados Governamentais")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/atualizado com sucesso/i);
    expect(onMutated).toHaveBeenCalledTimes(1);
  });

  it("sinaliza o refresh do histórico após pausar e reativar Interesse com sucesso", async () => {
    const user = userEvent.setup();
    const onMutated = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: [SAMPLE_INTERESTS[0]], total: 1 });
      }
      if (url === "/api/interests/1/pause" && init?.method === "POST") {
        return jsonResponse({ ...SAMPLE_INTERESTS[0], status: "paused" }, 200);
      }
      if (url === "/api/interests/1/reactivate" && init?.method === "POST") {
        return jsonResponse({ ...SAMPLE_INTERESTS[0], status: "active" }, 200);
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel onMutated={onMutated} />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /^pausar$/i }));
    expect(await within(card).findByText("Pausado")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/pausado com sucesso/i);
    expect(onMutated).toHaveBeenCalledTimes(1);

    await user.click(within(card).getByRole("button", { name: /^reativar$/i }));
    expect(await within(card).findByText("Ativo")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/reativado com sucesso/i);
    expect(onMutated).toHaveBeenCalledTimes(2);
  });

  it("sinaliza o refresh do histórico após excluir Interesse com sucesso", async () => {
    const user = userEvent.setup();
    const onMutated = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: SAMPLE_INTERESTS, total: 2 });
      }
      if (url === "/api/interests/1" && init?.method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel onMutated={onMutated} />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /^excluir$/i }));
    await user.click(within(card).getByRole("button", { name: /confirmar exclusão/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(/excluído com sucesso/i);
    expect(onMutated).toHaveBeenCalledTimes(1);
  });

  it("não sinaliza o refresh do histórico quando a mutação falha", async () => {
    const user = userEvent.setup();
    const onMutated = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/interests" && (!init?.method || init.method === "GET")) {
        return jsonResponse({ interests: SAMPLE_INTERESTS, total: 2 });
      }
      if (url === "/api/interests/1" && init?.method === "DELETE") {
        return jsonResponse({ detail: "Interesse não encontrado." }, 404);
      }
      throw new Error(`Chamada inesperada: ${url}`);
    });

    render(<InterestsPanel onMutated={onMutated} />);

    const card = (await screen.findByText("Inteligência Artificial no Setor Público")).closest(
      "article",
    )!;
    await user.click(within(card).getByRole("button", { name: /^excluir$/i }));
    await user.click(within(card).getByRole("button", { name: /confirmar exclusão/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/interesse não encontrado/i);
    expect(onMutated).not.toHaveBeenCalled();
  });
});



