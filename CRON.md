# Execução agendada do crawler

O crawler Scrapy é executado diariamente pelo **Vercel Schedules** em um
**projeto Vercel independente** localizado em `scraper/` (separado da API
principal). O agendamento fica em `scraper/vercel.json` e a Vercel chama o
endpoint autenticado `GET /api/cron/scrape`.

> Os Schedules substituem os Cron Jobs legados. A Vercel envia a requisição com
> `user-agent: vercel-cron/1.0`, o header `x-vercel-cron-schedule` e, quando
> `CRON_SECRET` está definido, `Authorization: Bearer <CRON_SECRET>`.

## Criar o projeto do Scraper na Vercel

1. No painel da Vercel, importe este mesmo repositório em **Add New > Project**.
2. Em **Root Directory**, selecione `scraper`.
3. Mantenha `scraper/vercel.json` e `scraper/requirements.txt` (não sobrescreva
   `Build Command` ou `Install Command`).
4. Confirme que **Fluid compute** está habilitado e que a duração máxima da
   função é `300s` (Hobby) ou `800s` (Pro).
5. Configure as variáveis de ambiente abaixo **antes** do deploy em Production.

## Como funciona

1. A Vercel dispara `GET /api/cron/scrape` no projeto do scraper na janela do
   horário configurado em `scraper/vercel.json`.
2. O endpoint valida o header `Authorization: Bearer <CRON_SECRET>` enviado
   automaticamente pela Vercel.
3. O spider `edital` roda em um subprocesso dentro de `scraper/` com
   `CLOSESPIDER_TIMEOUT=<SCRAPE_TIMEOUT_SECONDS>`.
4. O pipeline consulta os Interesses ativos, avalia relevância e dispara
   notificações chamando a API principal via `API_BASE_URL` e `API_SECRET_KEY`.

Configuração atual (`scraper/vercel.json`):

```json
"schedules": {
  "scrape-editais": {
    "schedule": "0 13 * * *",
    "path": "/api/cron/scrape",
    "requestMethod": "GET"
  }
}
```

`0 13 * * *` = todos os dias às 13:00 UTC (10:00 no horário de Brasília). Como
os Schedules usam jitter, a execução começa dentro de uma janela curta após o
horário agendado (15 minutos no Hobby; 1 minuto por padrão no Pro).

## Fuso horário e jitter

- O fuso padrão é **UTC**. Para usar outro fuso, adicione `timezone` com um nome
  IANA e ajuste a expressão cron em `scraper/vercel.json`:

  ```json
  "scrape-editais": {
    "schedule": "0 10 * * *",
    "timezone": "America/Sao_Paulo",
    "path": "/api/cron/scrape",
    "requestMethod": "GET"
  }
  ```

- No Pro/Enterprise, `jitter` aceita de 1 a 15 minutos (padrão: 1). No Hobby, a
  janela é sempre 15 minutos. O intervalo mínimo entre execuções precisa ser
  maior ou igual ao jitter; como o crawl é diário, não há conflito.

## Variáveis de ambiente na Vercel

Configure no projeto independente do **Scraper** (`Root Directory = scraper`, em Production):

| Variável | Descrição |
|---|---|
| `CRON_SECRET` | Segredo usado pela Vercel no header `Authorization`. Gere com `openssl rand -hex 32`. |
| `SCRAPE_TIMEOUT_SECONDS` | Tempo máximo do spider, em segundos (até `760`). Padrão: `240`. |
| `API_BASE_URL` | URL pública da API principal (ex.: `https://gov-oportunidades-scraping.vercel.app`). Obrigatória para o crawler chamar os endpoints internos. |
| `API_SECRET_KEY` | Chave `X-API-Key` usada pelo crawler nas rotas internas da API principal. |

> [!IMPORTANT]
> Sem `CRON_SECRET` o endpoint responde `503` e o schedule falha. O segredo
> precisa estar definido **antes** do deploy que ativa o agendamento.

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

1. No painel da Vercel do projeto **Scraper**, confirme que **Fluid compute**
   está habilitado e que a duração máxima da função é `300s` (Hobby) ou `800s` (Pro).
2. Ajuste `SCRAPE_TIMEOUT_SECONDS` ao limite do projeto. O endpoint aceita até
   `760` (o subprocesso recebe mais 30s de folga).
3. Se ainda assim faltar tempo, reduza `CONCURRENT_REQUESTS_PER_DOMAIN` para
   evitar throttling do portal ou avalie dividir o crawl em mais execuções.

## Gerenciar o schedule

Dentro de `scraper/` (ou com o projeto do scraper linkado pela CLI):

```bash
# Executa agora (diagnóstico)
vercel schedules invoke scrape-editais

# Desabilita / habilita sem redeploy
vercel schedules disable scrape-editais
vercel schedules enable scrape-editais
```

Schedules estáticos ficam **ativos em Production** e **inativos em Preview** por
padrão. O agendamento só é criado quando o deploy se torna o deploy de produção.

## Execução manual via HTTP (diagnóstico)

```bash
curl -i \
  -H "Authorization: Bearer $CRON_SECRET" \
  https://seu-projeto-scraper.vercel.app/api/cron/scrape
```

A resposta inclui `returncode` e os finais de `stdout`/`stderr` para diagnóstico.
Em caso de timeout, a resposta é `504`.

## Execução local via cron (alternativa)

O script `scripts/run_crawl.sh` continua disponível para execução local:

- Lock para evitar concorrência (`.crawl.lock`)
- Carrega `.env`
- Usa `mp_env/` se existir, senão `scrapy` global
- Executa `scrapy crawl edital` dentro de `scraper/`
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
