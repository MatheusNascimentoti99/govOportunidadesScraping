"""
admin_routes.py – Endpoints administrativos para gestão de Usuários por Admin.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from .auth import AuthenticatedUser, require_admin
from .email_service import send_registration_decision_email
from .models import get_db
from .schemas import AdminUserItem, AdminUsersListResponse, ErrorResponse, UserStatus

admin_router = APIRouter(prefix="/api/admin", tags=["Administração"])


def _row_to_admin_user(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": row[0],
        "email": row[1],
        "role": row[2],
        "status": row[3],
        "created_at": row[4],
        "updated_at": row[5],
    }


def _transition_user_status(
    conn,
    *,
    user_id: int,
    allowed_statuses: tuple[UserStatus, UserStatus],
    new_status: UserStatus,
    conflict_detail: str,
    revoke_access: bool = False,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        if revoke_access:
            cur.execute(
                """
                UPDATE users
                SET status = %s,
                    token_version = token_version + 1,
                    updated_at = NOW()
                WHERE id = %s AND status IN (%s, %s)
                RETURNING id, email, role, status, created_at, updated_at
                """,
                (new_status, user_id, allowed_statuses[0], allowed_statuses[1]),
            )
        else:
            cur.execute(
                """
                UPDATE users
                SET status = %s, updated_at = NOW()
                WHERE id = %s AND status IN (%s, %s)
                RETURNING id, email, role, status, created_at, updated_at
                """,
                (new_status, user_id, allowed_statuses[0], allowed_statuses[1]),
            )
        updated = cur.fetchone()
        if updated:
            if revoke_access:
                cur.execute(
                    """
                    UPDATE password_reset_tokens
                    SET used_at = %s
                    WHERE user_id = %s AND used_at IS NULL
                    """,
                    (datetime.now(timezone.utc), user_id),
                )
            conn.commit()
            return _row_to_admin_user(updated)

        cur.execute(
            """
            SELECT id, email, role, status
            FROM users
            WHERE id = %s
            LIMIT 1
            """,
            (user_id,),
        )
        existing = cur.fetchone()

    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuário não encontrado.",
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=conflict_detail,
    )


@admin_router.get(
    "/users",
    response_model=AdminUsersListResponse,
    summary="Listar todos os Usuários",
    description="Retorna todos os Usuários cadastrados (pendentes, aprovados e recusados).",
    responses={
        200: {"description": "Lista de Usuários retornada com sucesso.", "model": AdminUsersListResponse},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        403: {"description": "Acesso restrito a Admin.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def list_users(
    _admin: AuthenticatedUser = Depends(require_admin),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, email, role, status, created_at, updated_at
            FROM users
            ORDER BY id ASC
            """
        )
        rows = cur.fetchall()

    users = [_row_to_admin_user(row) for row in rows]
    return {"users": users, "total": len(users)}


@admin_router.post(
    "/users/{user_id}/approve",
    response_model=AdminUserItem,
    summary="Aprovar Usuário",
    description=(
        "Altera o Status do Usuário de `pending` ou `rejected` para `approved` e envia "
        "automaticamente um e-mail SMTP best-effort comunicando a aprovação com link para o login."
    ),
    responses={
        200: {"description": "Usuário aprovado com sucesso.", "model": AdminUserItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        403: {"description": "Acesso restrito a Admin.", "model": ErrorResponse},
        404: {"description": "Usuário não encontrado.", "model": ErrorResponse},
        409: {"description": "Usuário já está aprovado.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def approve_user(
    user_id: int,
    _admin: AuthenticatedUser = Depends(require_admin),
    conn=Depends(get_db),
):
    user = _transition_user_status(
        conn,
        user_id=user_id,
        allowed_statuses=("pending", "rejected"),
        new_status="approved",
        conflict_detail="Este Usuário já está aprovado.",
    )
    send_registration_decision_email(user["email"], "approved")
    return user


@admin_router.post(
    "/users/{user_id}/reject",
    response_model=AdminUserItem,
    summary="Recusar Usuário",
    description=(
        "Altera o Status do Usuário de `pending` ou `approved` para `rejected`, derruba "
        "sessões ativas, invalida tokens pendentes de redefinição de senha na mesma transação "
        "e envia automaticamente um e-mail SMTP best-effort comunicando a recusa. "
        "Um Admin não pode recusar o próprio acesso."
    ),
    responses={
        200: {"description": "Usuário recusado com sucesso.", "model": AdminUserItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        403: {"description": "Acesso restrito a Admin.", "model": ErrorResponse},
        404: {"description": "Usuário não encontrado.", "model": ErrorResponse},
        409: {"description": "Usuário já está recusado ou tentativa de auto-recusa.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def reject_user(
    user_id: int,
    admin: AuthenticatedUser = Depends(require_admin),
    conn=Depends(get_db),
):
    if user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Um Admin não pode recusar o próprio acesso.",
        )

    user = _transition_user_status(
        conn,
        user_id=user_id,
        allowed_statuses=("pending", "approved"),
        new_status="rejected",
        conflict_detail="Este Usuário já está recusado.",
        revoke_access=True,
    )
    send_registration_decision_email(user["email"], "rejected")
    return user
