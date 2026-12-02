"""
interest_routes.py – Endpoints autenticados para gestão de Interesses do Usuário.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status

from .auth import AuthenticatedUser, get_current_user
from .models import get_db
from .schemas import (
    ErrorResponse,
    InterestCreateRequest,
    InterestItem,
    InterestsListResponse,
    InterestStatus,
    InterestUpdateRequest,
)
from .triage_terms_service import (
    TriageTermsServiceUnavailableError,
    TriageTermsUpstreamError,
    generate_triage_terms,
)

interests_router = APIRouter(prefix="/api/interests", tags=["Interesses"])


def _resolve_triage_terms(title: str, description: str, triage_terms: list[str]) -> list[str]:
    if triage_terms:
        return triage_terms
    try:
        return generate_triage_terms(title=title, description=description)
    except TriageTermsServiceUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.detail,
        ) from exc
    except TriageTermsUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=exc.detail,
        ) from exc


def _row_to_interest(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": row[0],
        "title": row[1],
        "description": row[2],
        "triage_terms": list(row[3] or []),
        "status": row[4],
        "created_at": row[5],
        "updated_at": row[6],
    }


def _transition_interest_status(
    conn,
    *,
    interest_id: int,
    user_id: int,
    expected_status: InterestStatus,
    new_status: InterestStatus,
    conflict_detail: str,
) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE interests
            SET status = %s,
                updated_at = GREATEST(CLOCK_TIMESTAMP(), updated_at + INTERVAL '1 microsecond')
            WHERE id = %s AND user_id = %s AND status = %s
            RETURNING id, title, description, triage_terms, status, created_at, updated_at
            """,
            (new_status, interest_id, user_id, expected_status),
        )
        updated = cur.fetchone()
        if updated:
            conn.commit()
            return _row_to_interest(updated)

        cur.execute(
            """
            SELECT id
            FROM interests
            WHERE id = %s AND user_id = %s
            LIMIT 1
            """,
            (interest_id, user_id),
        )
        existing = cur.fetchone()

    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interesse não encontrado.",
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=conflict_detail,
    )


@interests_router.get(
    "",
    response_model=InterestsListResponse,
    summary="Listar Interesses do Usuário autenticado",
    description="Retorna exclusivamente os Interesses pertencentes ao Usuário autenticado.",
    responses={
        200: {"description": "Lista de Interesses retornada com sucesso.", "model": InterestsListResponse},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def list_interests(
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, description, triage_terms, status, created_at, updated_at
            FROM interests
            WHERE user_id = %s
            ORDER BY id DESC
            """,
            (current_user.id,),
        )
        rows = cur.fetchall()

    interests = [_row_to_interest(row) for row in rows]
    return {"interests": interests, "total": len(interests)}


@interests_router.post(
    "",
    response_model=InterestItem,
    status_code=status.HTTP_201_CREATED,
    summary="Criar novo Interesse",
    description=(
        "Cria um novo Interesse ativo pertencente ao Usuário autenticado, com título curto, "
        "descrição em linguagem natural e termos de triagem opcionais (gerados automaticamente "
        "via OpenRouter quando omitidos ou vazios)."
    ),
    responses={
        201: {"description": "Interesse criado com sucesso.", "model": InterestItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        422: {"description": "Dados inválidos."},
        502: {"description": "Falha ao gerar termos de triagem automaticamente via OpenRouter.", "model": ErrorResponse},
        503: {"description": "Banco de dados ou serviço de geração de termos indisponível.", "model": ErrorResponse},
    },
)
def create_interest(
    body: InterestCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    resolved_terms = _resolve_triage_terms(body.title, body.description, body.triage_terms)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO interests (user_id, title, description, triage_terms, status)
            VALUES (%s, %s, %s, %s, 'active')
            RETURNING id, title, description, triage_terms, status, created_at, updated_at
            """,
            (current_user.id, body.title, body.description, resolved_terms),
        )
        row = cur.fetchone()
        conn.commit()

    return _row_to_interest(row)


@interests_router.get(
    "/{interest_id}",
    response_model=InterestItem,
    summary="Consultar um Interesse",
    description="Retorna os dados de um Interesse pertencente ao Usuário autenticado.",
    responses={
        200: {"description": "Interesse encontrado.", "model": InterestItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        404: {"description": "Interesse não encontrado.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def get_interest(
    interest_id: int,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, description, triage_terms, status, created_at, updated_at
            FROM interests
            WHERE id = %s AND user_id = %s
            LIMIT 1
            """,
            (interest_id, current_user.id),
        )
        row = cur.fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interesse não encontrado.",
        )

    return _row_to_interest(row)


@interests_router.put(
    "/{interest_id}",
    response_model=InterestItem,
    summary="Editar Interesse",
    description=(
        "Atualiza título, descrição em linguagem natural e termos de triagem de um Interesse "
        "do Usuário autenticado, avançando `updated_at` para versionamento das Avaliações de Relevância. "
        "Quando `triage_terms` é omitido ou vazio, novos termos são gerados automaticamente via OpenRouter."
    ),
    responses={
        200: {"description": "Interesse atualizado com sucesso.", "model": InterestItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        404: {"description": "Interesse não encontrado.", "model": ErrorResponse},
        422: {"description": "Dados inválidos."},
        502: {"description": "Falha ao gerar termos de triagem automaticamente via OpenRouter.", "model": ErrorResponse},
        503: {"description": "Banco de dados ou serviço de geração de termos indisponível.", "model": ErrorResponse},
    },
)
def update_interest(
    interest_id: int,
    body: InterestUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    if body.triage_terms:
        resolved_terms = body.triage_terms
    else:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id
                FROM interests
                WHERE id = %s AND user_id = %s
                LIMIT 1
                """,
                (interest_id, current_user.id),
            )
            existing = cur.fetchone()

        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Interesse não encontrado.",
            )

        resolved_terms = _resolve_triage_terms(body.title, body.description, body.triage_terms)

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE interests
            SET title = %s,
                description = %s,
                triage_terms = %s,
                updated_at = GREATEST(CLOCK_TIMESTAMP(), updated_at + INTERVAL '1 microsecond')
            WHERE id = %s AND user_id = %s
            RETURNING id, title, description, triage_terms, status, created_at, updated_at
            """,
            (body.title, body.description, resolved_terms, interest_id, current_user.id),
        )
        row = cur.fetchone()
        if row:
            conn.commit()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interesse não encontrado.",
        )

    return _row_to_interest(row)


@interests_router.post(
    "/{interest_id}/pause",
    response_model=InterestItem,
    summary="Pausar Interesse",
    description="Altera o status de um Interesse ativo do Usuário para `paused`, preservando todos os dados.",
    responses={
        200: {"description": "Interesse pausado com sucesso.", "model": InterestItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        404: {"description": "Interesse não encontrado.", "model": ErrorResponse},
        409: {"description": "Interesse já está pausado.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def pause_interest(
    interest_id: int,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    return _transition_interest_status(
        conn,
        interest_id=interest_id,
        user_id=current_user.id,
        expected_status="active",
        new_status="paused",
        conflict_detail="Este Interesse já está pausado.",
    )


@interests_router.post(
    "/{interest_id}/reactivate",
    response_model=InterestItem,
    summary="Reativar Interesse",
    description="Altera o status de um Interesse pausado do Usuário para `active`, preservando todos os dados.",
    responses={
        200: {"description": "Interesse reativado com sucesso.", "model": InterestItem},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        404: {"description": "Interesse não encontrado.", "model": ErrorResponse},
        409: {"description": "Interesse já está ativo.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def reactivate_interest(
    interest_id: int,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    return _transition_interest_status(
        conn,
        interest_id=interest_id,
        user_id=current_user.id,
        expected_status="paused",
        new_status="active",
        conflict_detail="Este Interesse já está ativo.",
    )


@interests_router.delete(
    "/{interest_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Excluir Interesse",
    description="Remove permanentemente um Interesse pertencente ao Usuário autenticado.",
    responses={
        204: {"description": "Interesse excluído com sucesso."},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        404: {"description": "Interesse não encontrado.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def delete_interest(
    interest_id: int,
    current_user: AuthenticatedUser = Depends(get_current_user),
    conn=Depends(get_db),
):
    with conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM interests
            WHERE id = %s AND user_id = %s
            RETURNING id
            """,
            (interest_id, current_user.id),
        )
        deleted = cur.fetchone()
        if deleted:
            conn.commit()

    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interesse não encontrado.",
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)
