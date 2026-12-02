"""
admin_routes.py – Endpoints administrativos para gestão de Usuários por Admin.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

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
    expected_status: UserStatus,
    new_status: UserStatus,
    conflict_detail: str,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE users
            SET status = %s, updated_at = NOW()
            WHERE id = %s AND status = %s
            RETURNING id, email, role, status, created_at, updated_at
            """,
            (new_status, user_id, expected_status),
        )
        updated = cur.fetchone()
        if updated:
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
    description="Retorna todos os Usuários cadastrados (pendentes, ativos, recusados e desativados).",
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
    summary="Aprovar Usuário pendente",
    description=(
        "Altera o status de um Usuário `pending` para `active` e envia automaticamente "
        "um e-mail SMTP comunicando a aprovação com link para o painel web."
    ),
    responses={
        200: {"description": "Usuário aprovado com sucesso.", "model": AdminUserItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        403: {"description": "Acesso restrito a Admin.", "model": ErrorResponse},
        404: {"description": "Usuário não encontrado.", "model": ErrorResponse},
        409: {"description": "Usuário não está pendente de aprovação.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def approve_user(
    user_id: int,
    background_tasks: BackgroundTasks,
    _admin: AuthenticatedUser = Depends(require_admin),
    conn=Depends(get_db),
):
    user = _transition_user_status(
        conn,
        user_id=user_id,
        expected_status="pending",
        new_status="active",
        conflict_detail="Apenas Usuários com status pendente podem ser aprovados.",
    )
    background_tasks.add_task(send_registration_decision_email, user["email"], "approved")
    return user


@admin_router.post(
    "/users/{user_id}/reject",
    response_model=AdminUserItem,
    summary="Recusar Usuário pendente",
    description=(
        "Altera o status de um Usuário `pending` para `rejected` e envia automaticamente "
        "um e-mail SMTP comunicando a recusa."
    ),
    responses={
        200: {"description": "Usuário recusado com sucesso.", "model": AdminUserItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        403: {"description": "Acesso restrito a Admin.", "model": ErrorResponse},
        404: {"description": "Usuário não encontrado.", "model": ErrorResponse},
        409: {"description": "Usuário não está pendente de aprovação.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def reject_user(
    user_id: int,
    background_tasks: BackgroundTasks,
    _admin: AuthenticatedUser = Depends(require_admin),
    conn=Depends(get_db),
):
    user = _transition_user_status(
        conn,
        user_id=user_id,
        expected_status="pending",
        new_status="rejected",
        conflict_detail="Apenas Usuários com status pendente podem ser recusados.",
    )
    background_tasks.add_task(send_registration_decision_email, user["email"], "rejected")
    return user


@admin_router.post(
    "/users/{user_id}/disable",
    response_model=AdminUserItem,
    summary="Desativar Usuário ativo",
    description=(
        "Altera o status de um Usuário `active` para `disabled`, bloqueando imediatamente "
        "sessões ativas e novos logins. Um Admin não pode desativar o próprio acesso."
    ),
    responses={
        200: {"description": "Usuário desativado com sucesso.", "model": AdminUserItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        403: {"description": "Acesso restrito a Admin.", "model": ErrorResponse},
        404: {"description": "Usuário não encontrado.", "model": ErrorResponse},
        409: {"description": "Usuário não está ativo ou tentativa de auto-desativação.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def disable_user(
    user_id: int,
    admin: AuthenticatedUser = Depends(require_admin),
    conn=Depends(get_db),
):
    if user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Um Admin não pode desativar o próprio acesso.",
        )

    return _transition_user_status(
        conn,
        user_id=user_id,
        expected_status="active",
        new_status="disabled",
        conflict_detail="Apenas Usuários ativos podem ser desativados.",
    )
