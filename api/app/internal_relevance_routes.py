"""
internal_relevance_routes.py – Endpoints internos para Avaliação de Relevância pelo crawler Scrapy.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, status

from .models import get_db
from .routes import verify_api_key
from .schemas import (
    ActiveInterestsResponse,
    ErrorResponse,
    RelevanceEvaluationBatchRequest,
    RelevanceEvaluationBatchResponse,
)

internal_relevance_router = APIRouter(
    prefix="/api/internal",
    tags=["Interno - Scraper"],
)


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@internal_relevance_router.get(
    "/interests/active",
    response_model=ActiveInterestsResponse,
    dependencies=[Depends(verify_api_key)],
    summary="Listar Interesses ativos de Usuários aprovados com avaliações vigentes",
    description=(
        "Retorna todos os Interesses com status `active` pertencentes a Usuários com status `approved`, "
        "incluindo as Avaliações de Relevância já persistidas cuja versão `interest_updated_at` "
        "corresponde exatamente ao `updated_at` atual do Interesse."
    ),
    responses={
        200: {
            "description": "Lista de Interesses ativos e avaliações vigentes retornada com sucesso.",
            "model": ActiveInterestsResponse,
        },
        403: {"description": "API Key inválida.", "model": ErrorResponse},
        503: {"description": "Serviço ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def list_active_interests(conn=Depends(get_db)):
    """Retorna Interesses ativos de Usuários aprovados e suas Avaliações de Relevância da versão atual."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, i.user_id, i.title, i.description, i.triage_terms, i.updated_at
            FROM interests AS i
            JOIN users AS u ON u.id = i.user_id
            WHERE i.status = 'active' AND u.status = 'approved'
            ORDER BY i.id ASC
            """
        )
        interest_rows = cur.fetchall()

        evaluations_by_version: dict[tuple[int, datetime], list[dict[str, Any]]] = {}
        if interest_rows:
            cur.execute(
                """
                SELECT
                    re.interest_id,
                    re.interest_updated_at,
                    re.edital_url,
                    re.stage_1_passed,
                    re.decision,
                    re.justification,
                    re.evaluated_at
                FROM relevance_evaluations AS re
                JOIN interests AS i
                  ON i.id = re.interest_id
                 AND i.updated_at = re.interest_updated_at
                JOIN users AS u
                  ON u.id = i.user_id
                WHERE i.status = 'active' AND u.status = 'approved'
                ORDER BY re.id ASC
                """
            )
            for row in cur.fetchall():
                key = (row[0], _to_utc(row[1]))
                evaluations_by_version.setdefault(key, []).append(
                    {
                        "edital_url": row[2],
                        "stage_1_passed": bool(row[3]),
                        "decision": row[4],
                        "justification": row[5],
                        "evaluated_at": row[6],
                    }
                )

    interests: list[dict[str, Any]] = []
    for row in interest_rows:
        interest_id = row[0]
        updated_at = row[5]
        version_key = (interest_id, _to_utc(updated_at))
        interests.append(
            {
                "id": interest_id,
                "user_id": row[1],
                "title": row[2],
                "description": row[3],
                "triage_terms": list(row[4] or []),
                "updated_at": updated_at,
                "evaluations": evaluations_by_version.get(version_key, []),
            }
        )

    return {"interests": interests, "total": len(interests)}


@internal_relevance_router.post(
    "/relevance-evaluations",
    response_model=RelevanceEvaluationBatchResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
    summary="Persistir lote de Avaliações de Relevância",
    description=(
        "Persiste Avaliações de Relevância concluídas pelo crawler Scrapy garantindo unicidade "
        "por `(edital_url, interest_id, interest_updated_at)` via `ON CONFLICT DO NOTHING`."
    ),
    responses={
        201: {
            "description": "Lote de Avaliações de Relevância processado com sucesso.",
            "model": RelevanceEvaluationBatchResponse,
        },
        403: {"description": "API Key inválida.", "model": ErrorResponse},
        422: {"description": "Dados da requisição inválidos."},
        503: {"description": "Serviço ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def create_relevance_evaluations(
    body: RelevanceEvaluationBatchRequest,
    conn=Depends(get_db),
):
    """Persiste em lote Avaliações de Relevância sem falhar em duplicatas da mesma versão."""
    saved = 0
    skipped = 0

    with conn.cursor() as cur:
        for item in body.evaluations:
            cur.execute(
                """
                INSERT INTO relevance_evaluations (edital_url, interest_id, interest_updated_at, stage_1_passed, decision, justification)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (edital_url, interest_id, interest_updated_at) DO NOTHING
                RETURNING id
                """,
                (
                    item.edital_url,
                    item.interest_id,
                    item.interest_updated_at,
                    item.stage_1_passed,
                    item.decision,
                    item.justification,
                ),
            )
            inserted = cur.fetchone()
            if inserted is not None:
                saved += 1
            else:
                skipped += 1
        conn.commit()

    return {
        "saved": saved,
        "skipped": skipped,
        "total": len(body.evaluations),
    }
