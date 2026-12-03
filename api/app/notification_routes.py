"""
notification_routes.py – Histórico autenticado das Notificações consolidadas do Usuário.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from .auth import AuthenticatedUser, get_current_user
from .models import get_db
from .schemas import ErrorResponse, SentNotificationsListResponse

notifications_router = APIRouter(prefix="/api/notifications", tags=["Notificações"])

_COUNT_NOTIFICATIONS_QUERY = """
    SELECT COUNT(*)
    FROM notifications
    WHERE user_id = %s
"""

_LIST_NOTIFICATIONS_QUERY = """
    SELECT n.id,
           n.edital_url,
           n.sent_at,
           COALESCE(m.matched_interests, '[]'::json) AS matched_interests
    FROM (
        SELECT id, user_id, edital_url, sent_at
        FROM notifications
        WHERE user_id = %s
        ORDER BY sent_at DESC, id DESC
        LIMIT %s OFFSET %s
    ) AS n
    LEFT JOIN LATERAL (
        SELECT json_agg(
                   json_build_object(
                       'interest_id', mi.interest_id,
                       'title', mi.title,
                       'status', mi.status,
                       'justification', mi.justification
                   )
                   ORDER BY mi.title, mi.interest_id
               ) AS matched_interests
        FROM (
            SELECT DISTINCT ON (i.id)
                   i.id AS interest_id,
                   i.title,
                   i.status,
                   ev.justification
            FROM relevance_evaluations AS ev
            JOIN interests AS i
              ON i.id = ev.interest_id
             AND i.user_id = n.user_id
            WHERE ev.edital_url = n.edital_url
              AND ev.decision = 'approved'
            ORDER BY i.id,
                     (ev.evaluated_at <= n.sent_at) DESC,
                     ev.evaluated_at DESC,
                     ev.id DESC
        ) AS mi
    ) AS m ON TRUE
    ORDER BY n.sent_at DESC, n.id DESC
"""


def _row_to_notification(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": row[0],
        "edital_url": row[1],
        "sent_at": row[2],
        "matched_interests": list(row[3] or []),
    }


@notifications_router.get(
    "",
    response_model=SentNotificationsListResponse,
    summary="Listar Notificações enviadas ao Usuário autenticado",
    description=(
        "Retorna exclusivamente as Notificações consolidadas do Usuário autenticado, "
        "paginadas via `limit` e `offset`, da mais recente para a mais antiga, enriquecidas "
        "com os Interesses que motivaram cada envio e suas justificativas de Avaliação de Relevância."
    ),
    responses={
        200: {
            "description": "Histórico de Notificações retornado com sucesso.",
            "model": SentNotificationsListResponse,
        },
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        422: {"description": "Parâmetros de paginação inválidos."},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def list_sent_notifications(
    limit: int = Query(
        20,
        ge=1,
        le=100,
        description="Quantidade máxima de Notificações retornadas.",
    ),
    offset: int = Query(
        0,
        ge=0,
        description="Quantidade de Notificações ignoradas antes da página.",
    ),
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(_COUNT_NOTIFICATIONS_QUERY, (current_user.id,))
        total_row = cur.fetchone()
        total = total_row[0] if total_row else 0

        cur.execute(_LIST_NOTIFICATIONS_QUERY, (current_user.id, limit, offset))
        rows = cur.fetchall()

    return {
        "notifications": [_row_to_notification(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
