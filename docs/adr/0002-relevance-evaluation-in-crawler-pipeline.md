# Execução da Avaliação de Relevância no pipeline do crawler

A **Avaliação de Relevância** em duas etapas (triagem rápida por termos seguida de julgamento semântico via OpenRouter sobre um recorte de ~4.000 caracteres do **Edital**) é executada no pipeline do Scrapy no GitHub Actions, e não nos endpoints da API FastAPI hospedada na Vercel. Como funções serverless da Vercel possuem limite curto de tempo de execução, processar múltiplas combinações de (**Edital**, **Interesse**) via LLM dentro da API causaria timeouts; assim, o crawler executa a análise e envia à API apenas os resultados para persistência no PostgreSQL e disparo das **Notificações** consolidadas.

## Considered Options

- **Avaliação de Relevância síncrona/background na API FastAPI (Vercel)**: descartada pelo risco de timeout em funções serverless ao encadear chamadas de LLM para vários **Interesses** ativos e vários **Editais** em uma mesma execução.
