# Frontend Next.js em monorepo com autenticação JWT na API FastAPI

Adotamos um frontend Next.js separado na pasta `web/` (monorepo) consumindo a API FastAPI via JWT emitido pela própria API (`/api/auth/*`), em vez de servir páginas HTML/HTMX diretamente pelo FastAPI ou usar um repositório separado.

## Considered Options

- **HTML/HTMX servido pelo FastAPI**: manteria um único deploy na Vercel, mas limitaria a experiência interativa da interface web de gestão de interesses e administração.
- **Repositório separado para o frontend**: isolaria os deploys, mas fragmentaria o versionamento de contratos da API, documentação e testes em dois repositórios.
