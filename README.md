# govOportunidadesScraping

Coletor inteligente (Scrapy), API RESTful (FastAPI) e interface web (Next.js) para monitorar oportunidades governamentais (editais) no portal do SIGEPE, extrair conteúdo de PDFs, realizar **Avaliação de Relevância** em duas etapas com IA centralizada na API (OpenRouter) e enviar **Notificações** consolidadas por e-mail com controle de deduplicação.

[![Vercel Deployment](https://img.shields.io/badge/API%20Docs-Vercel%20Live-0070F3?style=for-the-badge&logo=vercel&logoColor=white)](https://gov-oportunidades-scraping.vercel.app/docs)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com)
[![Scrapy](https://img.shields.io/badge/Scrapy-2.11+-red?style=for-the-badge&logo=scrapy)](https://scrapy.org)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)

<img width="1372" height="432" alt="image" src="https://github.com/user-attachments/assets/8eaef6de-88de-4976-8d78-5b6ee6178a31" />

---

## 🌐 Acesso em Produção (Live Demo)

A API RESTful está publicada e em execução na **Vercel Serverless**:

- 🚀 **Swagger UI (Interativo)**: [https://gov-oportunidades-scraping.vercel.app/docs](https://gov-oportunidades-scraping.vercel.app/docs)
- 📑 **ReDoc**: [https://gov-oportunidades-scraping.vercel.app/redoc](https://gov-oportunidades-scraping.vercel.app/redoc)
- 📋 **OpenAPI JSON Schema**: [https://gov-oportunidades-scraping.vercel.app/openapi.json](https://gov-oportunidades-scraping.vercel.app/openapi.json)

---

## 💡 Visão Geral da Arquitetura

O sistema opera de forma desacoplada entre a interface web Next.js, a API FastAPI e o crawler Scrapy:

1. **Cadastro e Aprovação**: Usuários se cadastram pela interface web (`web/`) e aguardam aprovação por um **Admin**.
2. **Gestão de Interesses**: Usuários aprovados cadastram múltiplos **Interesses** (título, descrição em linguagem natural e termos de triagem opcionais gerados via OpenRouter) e podem editá-los, pausá-los ou reativá-los.
3. **Coleta de Editais**: O robô Scrapy acessa o portal do SIGEPE, baixa os PDFs e extrai o texto via `pdfplumber`.
4. **Avaliação de Relevância em 2 Etapas**: O pipeline `RelevanceEvaluationPipeline` consulta os Interesses ativos e avaliações vigentes via API, executa a triagem rápida por termos localmente e delega o julgamento semântico em lotes à API interna — que é a única camada que interage com IA (com reaproveitamento por versão `updated_at` do Interesse).
5. **Notificação Consolidada por E-mail**: O pipeline `ConsolidatedNotificationPipeline` agrupa os Interesses aprovados por `(Usuário, Edital)` e solicita à API o envio de um único e-mail consolidado com deduplicação em banco (`notifications`), justificativas da IA e link para o painel web (`FRONTEND_URL`).
6. **Automação Contínua**: Execução diária pelo **Vercel Schedules** (endpoint `GET /api/internal/cron/scrape`), com alternativa de agendamento local via **Cron**. Veja [`CRON.md`](CRON.md).

---

## 📖 Endpoints da API

A documentação interativa completa com possibilidade de testes diretos pode ser acessada em [https://gov-oportunidades-scraping.vercel.app/docs](https://gov-oportunidades-scraping.vercel.app/docs).

### 🟢 Endpoints Públicos e Autenticados (Cookie `HttpOnly`)

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/api/auth/register` | Solicita cadastro de novo Usuário (`pending`). |
| `POST` | `/api/auth/login` | Autentica Usuário aprovado e emite cookie `HttpOnly` JWT. |
| `POST` | `/api/auth/logout` | Encerra a sessão autenticada. |
| `GET` | `/api/auth/me` | Retorna os dados do Usuário autenticado. |
| `POST` | `/api/auth/forgot-password` | Solicita link de recuperação de senha por e-mail. |
| `POST` | `/api/auth/reset-password/validate` | Valida token de redefinição de senha. |
| `POST` | `/api/auth/reset-password` | Conclui a redefinição de senha e invalida sessões ativas. |
| `GET` / `POST` | `/api/interests` | Lista ou cria Interesses do Usuário autenticado. |
| `GET` / `PUT` / `DELETE` | `/api/interests/{interest_id}` | Consulta, edita ou exclui um Interesse do Usuário. |
| `POST` | `/api/interests/{interest_id}/pause` | Pausa um Interesse ativo. |
| `POST` | `/api/interests/{interest_id}/reactivate` | Reativa um Interesse pausado. |
| `GET` | `/api/admin/users` | Lista todos os Usuários (restrito a Admin). |
| `POST` | `/api/admin/users/{user_id}/approve` | Aprova um Usuário (restrito a Admin). |
| `POST` | `/api/admin/users/{user_id}/reject` | Recusa ou revoga o acesso de um Usuário (restrito a Admin). |
| `GET` | `/api/health` | Verifica a integridade e disponibilidade da API. |

### 🔒 Endpoints Internos (Autenticação via `X-API-Key`)

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/internal/interests/active` | Lista Interesses ativos de Usuários aprovados e avaliações da versão atual. |
| `POST` | `/api/internal/relevance-evaluations` | Persiste em lote Avaliações de Relevância concluídas pelo crawler. |
| `POST` | `/api/internal/relevance-evaluations/evaluate` | Executa em lote o julgamento semântico da Etapa 2 via cliente OpenAI-compatível e persiste os resultados válidos. |
| `POST` | `/api/internal/notifications/send` | Valida Usuário aprovado, garante deduplicação por `(user_id, edital_url)` e envia e-mail consolidado. |

### ⏰ Endpoint de Schedule (Autenticação via `Authorization: Bearer`)

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/api/internal/cron/scrape` | Acionado pelo Vercel Schedules; executa o spider `edital` em subprocesso com timeout controlado. |

---

## 📁 Estrutura do Projeto

```
.
├── api/                                  # Aplicação FastAPI (Vercel Serverless / Docker)
│   ├── app/
│   │   ├── admin_routes.py               # Gestão administrativa de Usuários
│   │   ├── app.py                        # Configuração do FastAPI, OpenAPI tags e CORS
│   │   ├── auth.py                       # JWT, bcrypt e dependências de autenticação
│   │   ├── auth_routes.py                # Cadastro, login, sessão e recuperação de senha
│   │   ├── cron_routes.py                # Execução do spider pelo Vercel Schedules
│   │   ├── edital_summary_service.py     # Resumo de Edital via OpenRouter
│   │   ├── email_service.py              # Envio de e-mails transacionais e notificações consolidadas
│   │   ├── interest_routes.py            # CRUD e pausa/reativação de Interesses
│   │   ├── internal_relevance_routes.py  # Rotas internas de Interesses ativos e avaliações
│   │   ├── llm_client.py                 # Fábrica compartilhada de cliente OpenAI-compatível
│   │   ├── models.py                     # Camada de banco de dados PostgreSQL
│   │   ├── relevance_evaluation_service.py  # Avaliação semântica da Etapa 2 via cliente OpenAI-compatível
│   │   ├── routes.py                     # Rota interna de notificação consolidada e health check
│   │   ├── schemas.py                    # Schemas Pydantic com validação de dados
│   │   ├── settings.py                   # Variáveis de ambiente da API
│   │   └── triage_terms_service.py       # Geração automática de termos de triagem via OpenRouter
│   └── index.py                          # Ponto de entrada ASGI para Vercel
├── govoportunidades/                     # Scraper Scrapy
│   ├── spiders/
│   │   └── edital.py                     # Spider para o portal de editais SIGEPE
│   ├── items.py                          # Definição de itens do Scrapy
│   ├── pipelines.py                      # Pipelines de avaliação de relevância e notificação consolidada
│   └── settings.py                       # Configurações do Scrapy
├── web/                                  # Interface web Next.js
│   ├── next.config.ts                    # Proxy reverso /api/* para a API FastAPI
│   ├── vercel.json                       # Configuração de deploy e cabeçalhos na Vercel
│   └── .env.example                      # Exemplo de variáveis de ambiente do frontend
├── tests/                                # Bateria de testes automatizados (pytest)
├── scripts/
│   └── run_crawl.sh                      # Script de execução para cron com locks e logs
├── .github/workflows/
│   └── job.yml                           # Execução manual de contingência do crawler
├── docker-compose.yml                    # PostgreSQL + API FastAPI para ambiente local
├── Dockerfile                            # Container Docker para a API e Scraper
├── vercel.json                           # Build serverless e Vercel Schedules do crawler
├── requirements.txt                      # Dependências Python
└── README.md                             # Este arquivo
```

---

## 🛠️ Como Executar Localmente

### Pré-requisitos
- Python 3.10+
- Node.js 20+ (para a interface web em `web/`)
- Docker & Docker Compose (opcional, para rodar API e PostgreSQL locais)

### 1. Clonar o repositório

```bash
git clone https://github.com/MatheusNascimentoti99/govOportunidadesScraping.git
cd govOportunidadesScraping
```

### 2. Configurar o ambiente virtual

```bash
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows
.venv\Scripts\activate

pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Configurar variáveis de ambiente (`.env`)

```bash
cp .env.example .env
```

Edite o `.env` preenchendo suas configurações (veja a seção [Variáveis de Ambiente](#-variáveis-de-ambiente)).

### 4. Executando com Docker Compose (API + PostgreSQL)

```bash
docker compose up -d
```

Acesse a documentação local em: `http://localhost:8000/docs`

### 5. Executando o Crawler (Scrapy)

```bash
scrapy crawl edital -O saida.json -L INFO
```

### 6. Executando os Testes Automatizados

```bash
python -m pytest
```

### 7. Executando o Frontend Web (Next.js)

```bash
cd web
cp .env.example .env.local
npm install
npm run dev
```

Acesse o painel local em `http://localhost:3000`. Para rodar os testes do frontend:

```bash
cd web
npm test
```

---

## ⚙️ Variáveis de Ambiente

| Variável | Descrição | Exemplo |
|---|---|---|
| `DATABASE_URL` | String de conexão do PostgreSQL | `postgresql://govuser:govpassword@localhost:5432/govdb` |
| `JWT_SECRET_KEY` | Chave secreta para assinatura dos tokens JWT | `gerar_chave_jwt_segura` |
| `ADMIN_EMAIL` | E-mail do Admin inicial provisionado no startup | `admin@exemplo.com` |
| `ADMIN_PASSWORD` | Senha do Admin inicial provisionado no startup | `senha-admin-segura` |
| `FRONTEND_URL` | URL pública do painel web (CORS e links em e-mails) | `https://seu-painel.vercel.app` |
| `API_BASE_URL` | URL base da API usada pelo crawler e pelo proxy Next.js (`web/`) | `https://gov-oportunidades-scraping.vercel.app` |
| `API_SECRET_KEY` | Chave secreta compartilhada para rotas internas (`X-API-Key`) | `gerar_chave_secreta_forte` |
| `CRON_SECRET` | *(API/Vercel)* Segredo do Vercel Schedules, enviado como `Authorization: Bearer <CRON_SECRET>` | `gerar_segredo_de_cron_forte` |
| `SCRAPE_TIMEOUT_SECONDS` | *(API/Vercel)* Tempo máximo do spider dentro da função da Vercel | `240` |
| `EDITAL_MAX_TEXT_LENGTH` | *(Crawler)* Limite de caracteres do recorte de contexto do Edital enviado à API | `4000` |
| `RELEVANCE_EVAL_BATCH_SIZE` | *(Crawler)* Quantidade de Interesses por lote na Etapa 2 | `5` |
| `OPENROUTER_BASE_URL` | *(API)* Endpoint compatível com OpenAI usado pela API (padrão: OpenRouter) | `https://openrouter.ai/api/v1` |
| `SCRAPY_MAIL_HOST` | Host SMTP para envio de e-mails | `smtp.gmail.com` |
| `SCRAPY_MAIL_PORT` | Porta SMTP | `587` |
| `SCRAPY_MAIL_USER` | Usuário/E-mail remetente | `seu.email@gmail.com` |
| `SCRAPY_MAIL_PASS` | Senha de App SMTP | `SENHA_APP_16_DIGITOS` |
| `SCRAPY_MAIL_FROM` | E-mail exibido como remetente | `seu.email@gmail.com` |
| `OPENROUTER_API_KEY` | *(API)* Chave de API da OpenRouter para avaliação semântica, termos e resumo — nunca lida pelo crawler | `sk-or-v1-...` |
| `OPENROUTER_MODEL` | *(API)* Modelo de IA da OpenRouter | `deepseek/deepseek-chat-v3-0324:free` |
| `OPENROUTER_MAX_TEXT_LENGTH` | *(API)* Limite defensivo de caracteres enviados ao LLM | `4000` |

---

## ▲ Deploy do Frontend (Next.js) na Vercel

O frontend em `web/` deve ser publicado como um **projeto separado na Vercel**, mantendo o projeto da API FastAPI na raiz do repositório (`vercel.json`) inalterado.

### 1. Criar o projeto do Frontend na Vercel

1. No painel da Vercel, importe este mesmo repositório em **Add New > Project**.
2. Em **Root Directory**, selecione `web`.
3. Mantenha o preset **Next.js** (já definido em `web/vercel.json`) sem sobrescrever `Build Command` ou `Install Command`.
4. Em **Environment Variables**, configure para Production e Preview:
   - `API_BASE_URL`: URL pública da API FastAPI (ex.: `https://gov-oportunidades-scraping.vercel.app`), **sem barra final e sem `/api`**.

> [!NOTE]
> O arquivo `web/next.config.ts` faz proxy de `/api/:path*` para `${API_BASE_URL}/api/:path*` no mesmo domínio do frontend, permitindo que o cookie `HttpOnly` (`SameSite=Lax`) funcione sem problemas de CORS cross-site. Como o destino do rewrite é resolvido no build, sempre que alterar `API_BASE_URL` na Vercel é necessário acionar um novo deploy (Redeploy). Builds na Vercel falham imediatamente caso `API_BASE_URL` esteja ausente, inválida ou apontando para `localhost`.

### 2. Atualizar o projeto da API (Backend) na Vercel

No projeto da API FastAPI na Vercel, configure:
- `FRONTEND_URL`: URL pública gerada para o projeto do frontend (ex.: `https://seu-painel.vercel.app`), usada para CORS e links nos e-mails enviados pelo sistema.
- `COOKIE_SECURE`: deixe não definida (assume `true` automaticamente na Vercel) ou defina explicitamente como `true`.
- `CRON_SECRET`: segredo do Vercel Schedules (gere com `openssl rand -hex 32`). Sem ele, o schedule diário responde `503`.
- `SCRAPE_TIMEOUT_SECONDS`: opcional; tempo máximo do spider (padrão `240`).

O agendamento diário do crawler está declarado em [`vercel.json`](vercel.json) e
detalhado em [`CRON.md`](CRON.md). Confirme que a função da API tem **Fluid
compute** habilitado e duração máxima de pelo menos `300s`.

### 3. Deploy opcional via Vercel CLI

```bash
cd web
npx vercel
# Para publicar em produção:
npx vercel --prod
```

### 4. Solução de problemas

**`No Output Directory named "public" found after the Build completed`**

Esse erro indica que a Vercel tratou o projeto como **Other** (site estático), e não como Next.js. Nesse preset a Vercel procura uma pasta `public/`, que não existe em um app Next.js (o build gera `.next/`). Confira no projeto do **frontend**:

1. **Settings > General > Root Directory**: precisa ser `web` (não a raiz do repositório). A raiz contém apenas a API FastAPI.
2. **Settings > General > Framework Preset**: precisa ser **Next.js**. Se estiver **Other**, selecione Next.js e salve.
3. **Settings > General > Build Command** e **Install Command**: deixe em branco para usar os padrões (`next build` / `npm install`).
4. **Settings > General > Output Directory**: deixe em branco. Para Next.js a Vercel usa `.next` automaticamente.
5. Faça um novo **Redeploy** (deploys antigos mantêm a configuração antiga).

O arquivo [`web/vercel.json`](web/vercel.json) já declara `"framework": "nextjs"`, que sobrescreve o Framework Preset do painel — desde que o **Root Directory** esteja em `web`, para que a Vercel leia esse arquivo. O projeto da API (raiz) não deve ser reutilizado para o frontend: são dois projetos Vercel separados.

---

## 🤖 Automação no GitHub Actions

O repositório inclui um workflow configurado (`.github/workflows/job.yml`) para executar o coletor diariamente às 10:00 (BRT):

1. Faça o fork ou clone do repositório.
2. No GitHub, vá em **Settings** > **Secrets and variables** > **Actions**.
3. Adicione os segredos:
   - `API_BASE_URL` (ex: `https://gov-oportunidades-scraping.vercel.app`)
   - `API_SECRET_KEY` (chave secreta para comunicação interna)
   - Credenciais de IA (`OPENROUTER_*`) **apenas na API/Vercel**, nunca no repositório do crawler.
   - *(Opcional)* Variáveis `EDITAL_MAX_TEXT_LENGTH` (padrão `4000`) e `RELEVANCE_EVAL_BATCH_SIZE` (padrão `5`).
4. O robô coletará os editais, executará a triagem local e solicitará a Avaliação de Relevância semântica à API e o disparo das notificações consolidadas por e-mail.

---

## 📧 Configuração de E-mail (Gmail SMTP)

Para usar uma conta Gmail como remetente:
1. Acesse sua [Conta Google > Segurança](https://myaccount.google.com/security).
2. Ative a **Verificação em 2 etapas**.
3. Em [Senhas de App](https://myaccount.google.com/apppasswords), crie uma nova senha de aplicativo (ex: nomeie como `GovOportunidades`).
4. Utilize a senha de 16 caracteres gerada na variável `SCRAPY_MAIL_PASS`.

---

## 📄 Licença

Distribuído sob a licença MIT. Consulte `LICENSE` para obter mais informações.
