"""
cron_routes.py – Execução agendada do crawler Scrapy pelo Vercel Schedules.

A Vercel dispara um GET autenticado (`Authorization: Bearer <CRON_SECRET>`) no
horário definido em ``vercel.json``. Como o crawl pode levar alguns minutos,
o spider roda em um subprocesso com ``CLOSESPIDER_TIMEOUT`` e o restante do
processo aguarda o término dentro do limite de duração da função.
"""
from __future__ import annotations

import logging
import os
import secrets
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, status

from .settings import get_cron_secret

cron_router = APIRouter(prefix="/api/internal/cron", tags=["Interno - Cron"])
logger = logging.getLogger("uvicorn.error")

# A função da Vercel tem 300s por padrão (Hobby) e até 800s no Pro, com Fluid
# compute. O spider recebe um timeout menor e o subprocesso um limite adicional
# para encerrar com folga.
DEFAULT_SCRAPE_TIMEOUT_SECONDS = 240
MAX_SCRAPE_TIMEOUT_SECONDS = 760
SUBPROCESS_GRACE_SECONDS = 30

# Acelera o crawl para caber no limite da função. A idempotência do pipeline
# (deduplicação de notificações e reaproveitamento de avaliações) torna seguro
# repetir a execução.
DEFAULT_CONCURRENT_REQUESTS = 8
DEFAULT_CONCURRENT_REQUESTS_PER_DOMAIN = 4
DEFAULT_DOWNLOAD_DELAY = "0.5"
DEFAULT_RELEVANCE_BATCH_SIZE = "10"


def _verify_cron_secret(authorization: str | None) -> None:
    """Valida o header enviado automaticamente pela Vercel em tempo constante."""
    expected = get_cron_secret()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CRON_SECRET não configurada no servidor.",
        )
    if not authorization or not secrets.compare_digest(
        authorization, f"Bearer {expected}"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Credenciais de cron inválidas.",
        )


def _get_int_env(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("Valor inválido para %s (%r); usando %s.", name, raw, default)
        return default
    return max(minimum, min(value, maximum))


def _resolve_project_root() -> Path:
    """Localiza a raiz do projeto (onde ficam ``scrapy.cfg`` e o pacote do spider)."""
    cwd = Path.cwd()
    if (cwd / "scrapy.cfg").exists():
        return cwd
    # api/app/cron_routes.py -> raiz do repositório
    return Path(__file__).resolve().parents[2]


def _build_crawl_command(timeout_seconds: int) -> list[str]:
    return [
        sys.executable,
        "-m",
        "scrapy",
        "crawl",
        "edital",
        "-s",
        f"CLOSESPIDER_TIMEOUT={timeout_seconds}",
        "-s",
        f"CONCURRENT_REQUESTS={DEFAULT_CONCURRENT_REQUESTS}",
        "-s",
        f"CONCURRENT_REQUESTS_PER_DOMAIN={DEFAULT_CONCURRENT_REQUESTS_PER_DOMAIN}",
        "-s",
        f"DOWNLOAD_DELAY={DEFAULT_DOWNLOAD_DELAY}",
        "-s",
        "DOWNLOAD_TIMEOUT=30",
        "-s",
        "RETRY_TIMES=1",
        "-s",
        "AUTOTHROTTLE_ENABLED=False",
        "-s",
        "TELNETCONSOLE_ENABLED=False",
        "-s",
        "LOG_LEVEL=INFO",
    ]


def _build_crawl_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("SCRAPY_SETTINGS_MODULE", "govoportunidades.settings")
    env.setdefault("RELEVANCE_EVAL_BATCH_SIZE", DEFAULT_RELEVANCE_BATCH_SIZE)

    # Na Vercel, o crawler chama a própria API. Quando API_BASE_URL não estiver
    # configurada (ou apontar para localhost), usa a URL pública do deployment.
    api_base_url = env.get("API_BASE_URL", "").strip()
    if not api_base_url or "localhost" in api_base_url or "127.0.0.1" in api_base_url:
        host = (
            env.get("VERCEL_PROJECT_PRODUCTION_URL")
            or env.get("VERCEL_URL")
            or ""
        ).strip()
        if host:
            env["API_BASE_URL"] = f"https://{host}"
    return env


@cron_router.get(
    "/scrape",
    tags=["Interno - Cron"],
    summary="Executa o crawler Scrapy agendado pelo Vercel Schedules",
    description=(
        "Endpoint chamado pela Vercel no horário definido em `vercel.json`. "
        "Requer o header `Authorization: Bearer <CRON_SECRET>` enviado "
        "automaticamente pela Vercel. Executa o spider `edital` em um "
        "subprocesso com timeout controlado."
    ),
    responses={
        200: {"description": "Crawl executado (com ou sem itens coletados)."},
        403: {"description": "Segredo de cron inválido."},
        500: {"description": "O crawl terminou com erro."},
        503: {"description": "CRON_SECRET não configurada."},
        504: {"description": "O crawl excedeu o tempo máximo da função."},
    },
)
def trigger_scrape(
    authorization: str | None = Header(
        default=None,
        alias="Authorization",
        description="Header `Authorization: Bearer <CRON_SECRET>` enviado pela Vercel.",
    ),
):
    _verify_cron_secret(authorization)

    timeout_seconds = _get_int_env(
        "SCRAPE_TIMEOUT_SECONDS",
        DEFAULT_SCRAPE_TIMEOUT_SECONDS,
        minimum=30,
        maximum=MAX_SCRAPE_TIMEOUT_SECONDS,
    )
    project_root = _resolve_project_root()
    env = _build_crawl_env()
    command = _build_crawl_command(timeout_seconds)

    logger.info(
        "Vercel Schedules: iniciando crawl do spider 'edital' (timeout=%ss) em %s.",
        timeout_seconds,
        project_root,
    )

    try:
        completed = subprocess.run(
            command,
            cwd=project_root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds + SUBPROCESS_GRACE_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        logger.error(
            "Vercel Schedules: crawl excedeu %ss e foi interrompido.",
            timeout_seconds + SUBPROCESS_GRACE_SECONDS,
        )
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=(
                "Crawl excedeu o limite de "
                f"{timeout_seconds + SUBPROCESS_GRACE_SECONDS}s."
            ),
        ) from exc

    stdout_tail = (completed.stdout or "")[-4000:]
    stderr_tail = (completed.stderr or "")[-4000:]
    logger.info(
        "Vercel Schedules: crawl finalizado com código %s.", completed.returncode
    )

    if completed.returncode != 0:
        logger.error("Vercel Schedules: stderr (final): %s", stderr_tail)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "Crawl finalizou com erro.",
                "returncode": completed.returncode,
                "stdout_tail": stdout_tail,
                "stderr_tail": stderr_tail,
            },
        )

    return {
        "status": "ok",
        "returncode": completed.returncode,
        "stdout_tail": stdout_tail,
        "stderr_tail": stderr_tail,
    }
