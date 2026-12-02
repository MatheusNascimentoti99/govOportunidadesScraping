"""
routes.py – Endpoints internos de Notificação consolidada, verificação de X-API-Key e health check.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, status

from .email_service import send_consolidated_notification_email
from .models import get_db
from .schemas import (
    ErrorResponse,
    HealthResponse,
    NotificationSendRequest,
    NotificationSendResponse,
)
from .settings import get_api_secret_key

router = APIRouter()


# ─────────────────────────────────────────────────────────────────────────────
# Segurança
# ─────────────────────────────────────────────────────────────────────────────

def verify_api_key(
    x_api_key: str = Header(
        ...,
        alias="X-API-Key",
        description="Chave secreta compartilhada para autenticação em rotas internas.",
        examples=["sua-chave-secreta"],
    ),
) -> None:
    """Valida o cabeçalho X-API-Key com a variável API_SECRET_KEY em tempo constante."""
    expected_key = get_api_secret_key()
    if not expected_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API_SECRET_KEY não configurada no servidor.",
        )
    if not secrets.compare_digest(x_api_key, expected_key):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API Key inválida.",
        )


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints Internos (Scrapy / GitHub Actions)
# ─────────────────────────────────────────────────────────────────────────────

@router.post(
    "/api/internal/notifications/send",
    response_model=NotificationSendResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
    tags=["Interno - Notificações"],
    summary="Despachar Notificação consolidada de Edital por Usuário",
    description=(
        "Recebe os Interesses aprovados de um Usuário para um Edital, valida que o Usuário "
        "permanece aprovado (`approved`), garante deduplicação única por `(user_id, edital_url)` "
        "e agenda o envio assíncrono de um único e-mail consolidado."
    ),
    responses={
        202: {
            "description": "Notificação processada (enfileirada, duplicada ou ignorada).",
            "model": NotificationSendResponse,
        },
        403: {"description": "API Key inválida.", "model": ErrorResponse},
        422: {"description": "Dados da requisição inválidos."},
        503: {"description": "Serviço ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def send_notification(
    body: NotificationSendRequest,
    background_tasks: BackgroundTasks,
    conn=Depends(get_db),
):
    """
    Valida que o Usuário permanece aprovado, registra deduplicação única por
    `(user_id, edital_url)` e agenda o envio consolidado por e-mail.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, email, status
            FROM users
            WHERE id = %s
            LIMIT 1
            """,
            (body.user_id,),
        )
        user_row = cur.fetchone()
        if not user_row or user_row[2] != "approved":
            return {
                "status": "ignored",
                "message": "Usuário inexistente ou sem acesso aprovado.",
            }

        recipient_email: str = user_row[1]

        cur.execute(
            """
            INSERT INTO notifications (user_id, edital_url)
            VALUES (%s, %s)
            ON CONFLICT (user_id, edital_url) DO NOTHING
            RETURNING id
            """,
            (body.user_id, body.edital_url),
        )
        inserted = cur.fetchone()
        conn.commit()
        if inserted is None:
            return {
                "status": "already_sent",
                "message": "Notificação já enviada anteriormente.",
            }

    background_tasks.add_task(
        send_consolidated_notification_email,
        email=recipient_email,
        edital_url=body.edital_url,
        approved_interests=[item.model_dump() for item in body.approved_interests],
        summary=body.summary,
        text=body.text,
    )

    return {
        "status": "queued",
        "message": "Notificação enfileirada para envio assíncrono.",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Health check
# ─────────────────────────────────────────────────────────────────────────────

@router.get(
    "/api/health",
    response_model=HealthResponse,
    tags=["Sistema"],
    summary="Health check da API",
    description="Retorna o status operacional da API e timestamp atual em UTC.",
    responses={
        200: {"description": "API em funcionamento normal.", "model": HealthResponse},
    },
)
def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}
