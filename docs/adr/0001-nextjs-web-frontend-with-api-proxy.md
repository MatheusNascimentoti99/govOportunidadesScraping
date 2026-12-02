# Frontend separado em Next.js com proxy para a API FastAPI

Como o projeto evoluiu de uma API REST pura em FastAPI para incluir uma interface web de gestão de **Usuários**, **Interesses** e aprovação por **Admin**, decidimos construir o frontend em Next.js no diretório `web/` (monorepo com deploy separado na Vercel) em vez de servir templates SSR diretamente pelo FastAPI. As chamadas do navegador para `/api/*` são roteadas via rewrite/proxy do próprio Next.js para a API FastAPI, mantendo os cookies `HttpOnly` de autenticação no mesmo domínio sem expor tokens ao JavaScript do cliente nem depender de CORS permissivo entre origens distintas.

## Considered Options

- **Templates Jinja2 + HTMX servidos pelo FastAPI**: descartado porque acoplaria a evolução da interface web ao runtime Python serverless na Vercel e dificultaria o uso de componentes interativos modernos.
- **Next.js com chamadas diretas cross-origin para a URL da API**: descartado para evitar complexidade de cookies `SameSite=None`/`Secure` entre domínios diferentes na Vercel.
