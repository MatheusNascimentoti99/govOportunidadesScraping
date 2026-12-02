"""
routes.py – Endpoints internos de Notificação consolidada, verificação de X-API-Key e health check.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, status

from .edital_summary_service import summarize_edital_with_openrouter
from .email_service import EmailDeliveryError, send_consolidated_notification_email
from .models import get_db
from .schemas import (
    ErrorResponse,
    HealthResponse,
    NotificationSendRequest,
    NotificationSendResponse,
)
from .settings import get_api_secret_key, get_smtp_config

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
        "e envia um único e-mail consolidado com reversão do registro em caso de falha SMTP."
    ),
    responses={
        202: {
            "description": "Notificação processada (enfileirada, duplicada ou ignorada).",
            "model": NotificationSendResponse,
        },
        403: {"description": "API Key inválida.", "model": ErrorResponse},
        422: {"description": "Dados da requisição inválidos."},
        503: {"description": "Serviço SMTP ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def send_notification(
    body: NotificationSendRequest,
    conn=Depends(get_db),
):
    """
    Valida que o Usuário permanece aprovado, registra deduplicação única por
    `(user_id, edital_url)` e envia o e-mail consolidado (desfazendo o registro
    em caso de falha SMTP para permitir retentativa segura).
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

        if not get_smtp_config().is_configured:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Credenciais SMTP não configuradas no servidor.",
            )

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
        notification_id: int = inserted[0]

    final_summary = body.summary.strip()
    if not final_summary and body.text.strip():
        final_summary = summarize_edital_with_openrouter(body.text)

    try:
        send_consolidated_notification_email(
            email=recipient_email,
            edital_url=body.edital_url,
            approved_interests=body.approved_interests,
            summary=final_summary,
            text=body.text,
        )
    except EmailDeliveryError as exc:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM notifications WHERE id = %s",
                (notification_id,),
            )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Falha ao enviar notificação por e-mail no momento.",
        ) from exc

    return {
        "status": "queued",
        "message": "Notificação consolidada enviada com sucesso.",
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
