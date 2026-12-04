from contextlib import asynccontextmanager
import logging
import sys

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .admin_routes import admin_router
from .auth import bootstrap_initial_admin
from .auth_routes import auth_router
from .cron_routes import cron_router
from .interest_routes import interests_router
from .internal_relevance_routes import internal_relevance_router
from .models import get_db
from .notification_routes import notifications_router
from .routes import router
from .settings import get_admin_email, get_admin_password, get_frontend_url

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(application: FastAPI):
    if get_admin_email() and get_admin_password():
        db_provider = application.dependency_overrides.get(get_db, get_db)
        db_gen = db_provider()
        try:
            conn = next(db_gen)
            bootstrap_initial_admin(conn)
        except Exception as exc:
            logger.warning("Não foi possível provisionar o Admin inicial na inicialização: %s", exc)
        finally:
            try:
                db_gen.close()
            except Exception:
                pass
    yield

tags_metadata = [
    {
        "name": "Autenticação",
        "description": "Cadastro de Usuários, login com sessão em cookie HttpOnly, consulta de sessão e logout.",
    },
    {
        "name": "Interesses",
        "description": "Gestão de Interesses do Usuário autenticado: criação, listagem, edição, pausa, reativação e exclusão.",
    },
    {
        "name": "Administração",
        "description": "Gestão do Status do Usuário por Admin: listagem, aprovação e recusa.",
    },
    {
        "name": "Interno - Scraper",
        "description": "Endpoints consumidos pelo crawler Scrapy (GitHub Actions).",
    },
    {
        "name": "Interno - Notificações",
        "description": "Endpoint protegido por API Key para envio consolidado de notificações por e-mail com deduplicação.",
    },
    {
        "name": "Notificações",
        "description": "Histórico das Notificações consolidadas já enviadas ao Usuário autenticado.",
    },
    {
        "name": "Interno - Cron",
        "description": "Endpoint acionado pelo Vercel Schedules para executar o crawler Scrapy.",
    },
    {
        "name": "Sistema",
        "description": "Monitoramento de integridade e disponibilidade da API.",
    },
]

app = FastAPI(
    title="GovOportunidades – API de Monitoramento de Editais",
    description="""
API RESTful para cadastro e autenticação de **Usuários**, gestão de **Interesses** e envio de **Notificações** de **Editais** governamentais coletados pelo crawler Scrapy.

### Autenticação
* **Sessão Web**: JWT assinado armazenado em cookie `HttpOnly` emitido via `/api/auth/login`.
* **Endpoints Internos**: Requerem o cabeçalho HTTP `X-API-Key: <sua_chave_secreta>`.

### Documentação
* **Swagger UI (Interativa)**: `/docs`
* **ReDoc (Documentação em tela cheia)**: `/redoc`
* **OpenAPI JSON Schema**: `/openapi.json`
""",
    version="2.0.0",
    openapi_tags=tags_metadata,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_frontend_url()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(interests_router)
app.include_router(notifications_router)
app.include_router(admin_router)
app.include_router(internal_relevance_router)
app.include_router(cron_router)
app.include_router(router)

