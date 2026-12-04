"""
scraper/api/index.py – Projeto Vercel independente para execução agendada do Scrapy.

A Vercel dispara um GET autenticado (`Authorization: Bearer <CRON_SECRET>`) no
horário definido em ``scraper/vercel.json``. O spider `edital` roda em um
subprocesso com ``CLOSESPIDER_TIMEOUT`` e se comunica com a API principal via
``API_BASE_URL`` e ``API_SECRET_KEY``.
"""
from __future__ import annotations

import logging
import os
import secrets
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, status

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("govoportunidades.scraper")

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

app = FastAPI(
    title="GovOportunidades – Scraper Cron",
    version="1.0.0",
    docs_url="/docs",
    redoc_url=None,
)


def _get_cron_secret() -> str:
    return os.getenv("CRON_SECRET", "").strip()


def _verify_cron_secret(authorization: str | None) -> None:
    """Valida o header enviado automaticamente pela Vercel em tempo constante."""
    expected = _get_cron_secret()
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


def _resolve_scraper_root() -> Path:
    """Localiza a raiz do projeto do scraper (onde ficam ``scrapy.cfg`` e ``govoportunidades``)."""
    cwd = Path.cwd()
    if (cwd / "scrapy.cfg").exists():
        return cwd
    # scraper/api/index.py -> scraper/
    return Path(__file__).resolve().parents[1]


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
    return env


@app.get("/api/health")
def health():
    """Verifica a disponibilidade do serviço de scraping."""
    return {"status": "ok", "service": "scraper"}


@app.get(
    "/api/cron/scrape",
    summary="Executa o crawler Scrapy agendado pelo Vercel Schedules",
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
    scraper_root = _resolve_scraper_root()
    env = _build_crawl_env()
    command = _build_crawl_command(timeout_seconds)

    if not env.get("API_BASE_URL", "").strip():
        logger.warning(
            "API_BASE_URL não configurada no projeto do scraper; "
            "o pipeline usará o fallback padrão."
        )

    logger.info(
        "Vercel Schedules: iniciando crawl do spider 'edital' (timeout=%ss) em %s.",
        timeout_seconds,
        scraper_root,
    )

    try:
        completed = subprocess.run(
            command,
            cwd=scraper_root,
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
