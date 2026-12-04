# Execução agendada do crawler

O crawler Scrapy é executado diariamente pelo **Vercel Cron**, dentro da função
da API. O agendamento fica em `vercel.json` e a Vercel chama o endpoint
autenticado `GET /api/internal/cron/scrape`.

## Como funciona

1. A Vercel dispara `GET /api/internal/cron/scrape` no horário configurado em
   `vercel.json` (sempre em UTC).
2. O endpoint valida o header `Authorization: Bearer <CRON_SECRET>` enviado
   automaticamente pela Vercel.
3. O spider `edital` roda em um subprocesso com
   `CLOSESPIDER_TIMEOUT=<SCRAPE_TIMEOUT_SECONDS>`.
4. O pipeline consulta os Interesses ativos, avalia relevância pela API e envia
   as notificações consolidadas — exatamente como no fluxo anterior.

Configuração atual (`vercel.json`):

```json
"crons": [
  {
    "path": "/api/internal/cron/scrape",
    "schedule": "0 13 * * *"
  }
]
```

`0 13 * * *` = todos os dias às 13:00 UTC (10:00 no horário de Brasília).

## Variáveis de ambiente na Vercel

Configure no projeto da **API** (Production):

| Variável | Descrição |
|---|---|
| `CRON_SECRET` | Segredo usado pela Vercel no header `Authorization`. Gere com `openssl rand -hex 32`. |
| `SCRAPE_TIMEOUT_SECONDS` | Tempo máximo do spider, em segundos (até `760`). Padrão: `240`. |
| `API_BASE_URL` | URL pública da própria API (ex.: `https://gov-oportunidades-scraping.vercel.app`). Usada pelo crawler para chamar os endpoints internos. |
| `API_SECRET_KEY` | Chave `X-API-Key` usada pelo crawler nas rotas internas. |

> [!IMPORTANT]
> Sem `CRON_SECRET` o endpoint responde `503` e o cron falha. O segredo precisa
> estar definido **antes** do deploy que ativa o agendamento.

## Limite de duração

Com Fluid compute, a função da Vercel roda por até **300s** (Hobby) ou **800s**
(Pro). O spider é interrompido por `CLOSESPIDER_TIMEOUT` antes disso, e o que já
foi coletado é processado. Como as Avaliações de Relevância são reaproveitadas
por versão do Interesse e as Notificações têm deduplicação por
`(Usuário, Edital)`, repetições não duplicam e-mails.

> [!WARNING]
> O crawl completo do portal levou cerca de **11 minutos** com a configuração
> anterior (concorrência 1, sem limite de função). As novas configurações de
> concorrência reduzem o tempo, mas os 300s do plano Hobby podem não ser
> suficientes. Para cobrir todos os Editais em uma única execução, use o plano
> **Pro** com duração máxima de `800s` e `SCRAPE_TIMEOUT_SECONDS=760`.

Ajustes:

1. No painel da Vercel, confirme que **Fluid compute** está habilitado e que a
   duração máxima da função é `300s` (Hobby) ou `800s` (Pro).
2. Ajuste `SCRAPE_TIMEOUT_SECONDS` ao limite do projeto. O endpoint aceita até
   `760` (o subprocesso recebe mais 30s de folga).
3. Se ainda assim faltar tempo, reduza `CONCURRENT_REQUESTS_PER_DOMAIN` para
   evitar throttling do portal ou avalie dividir o crawl em mais execuções.

## Execução manual (diagnóstico)

```bash
curl -i \
  -H "Authorization: Bearer $CRON_SECRET" \
  https://gov-oportunidades-scraping.vercel.app/api/internal/cron/scrape
```

A resposta inclui `returncode` e os finais de `stdout`/`stderr` para diagnóstico.
Em caso de timeout, a resposta é `504`.

## Execução local via cron (alternativa)

O script `scripts/run_crawl.sh` continua disponível para execução local:

- Lock para evitar concorrência (`.crawl.lock`)
- Carrega `.env`
- Usa `mp_env/` se existir, senão `scrapy` global
- Salva export em `out/saida_YYYYMMDDTHHMMSSZ.json`
- Log em `logs/cron/crawl.log`

Exemplo de crontab diário às 08:05 (hora local):

```
5 8 * * * /bin/bash -lc 'cd caminho/para/projeto && chmod +x scripts/run_crawl.sh && ./scripts/run_crawl.sh'
```

> Dica: use caminhos absolutos e `bash -lc` para garantir variáveis de ambiente
> e PATH corretos.

## GitHub Actions

O agendamento `on.schedule` foi removido de `.github/workflows/job.yml` para não
duplicar execuções. O workflow permanece disponível apenas via
`workflow_dispatch` (execução manual de contingência).
