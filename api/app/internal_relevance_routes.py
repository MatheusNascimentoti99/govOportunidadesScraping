"""
internal_relevance_routes.py – Endpoints internos para Avaliação de Relevância pelo crawler Scrapy.
"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from fastapi import APIRouter, Depends, status

from .models import get_db
from .relevance_evaluation_service import (
    Stage2InterestCandidate,
    iter_stage2_evaluations,
)
from .routes import verify_api_key
from .schemas import (
    ActiveInterestsResponse,
    ErrorResponse,
    RelevanceEvaluationBatchRequest,
    RelevanceEvaluationBatchResponse,
    Stage2EvaluationBatchRequest,
    Stage2EvaluationBatchResponse,
)

internal_relevance_router = APIRouter(
    prefix="/api/internal",
    tags=["Interno - Scraper"],
)

logger = logging.getLogger("uvicorn.error")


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


def _build_stage2_result(
    *,
    interest_id: int,
    interest_updated_at: datetime,
    status_value: str,
    decision: str | None = None,
    justification: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "interest_id": interest_id,
        "interest_updated_at": interest_updated_at,
        "status": status_value,
        "decision": decision,
        "justification": justification,
        "error": error,
    }


@internal_relevance_router.post(
    "/relevance-evaluations/evaluate",
    response_model=Stage2EvaluationBatchResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(verify_api_key)],
    summary="Avaliar lote de itens na Etapa 2 (julgamento semântico via IA)",
    description=(
        "Classifica cada item do lote (reaproveitamento idempotente ou versão obsoleta/inelegível), "
        "executa o julgamento semântico via cliente OpenAI-compatível compartilhado para os elegíveis "
        "e persiste imediatamente cada sucesso com `stage_1_passed = true`."
    ),
    responses={
        200: {
            "description": "Lote da Etapa 2 processado com desfecho individual por item.",
            "model": Stage2EvaluationBatchResponse,
        },
        403: {"description": "API Key inválida.", "model": ErrorResponse},
        422: {"description": "Dados da requisição inválidos."},
        503: {"description": "Serviço ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def evaluate_relevance_stage2(
    body: Stage2EvaluationBatchRequest,
    conn=Depends(get_db),
):
    """Executa a Etapa 2 (avaliação semântica via IA) em lote com idempotência e isolamento de falhas."""
    unique_interest_ids = sorted({item.interest_id for item in body.items})
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, i.title, i.description, i.status, i.updated_at, u.status
            FROM interests AS i
            JOIN users AS u ON u.id = i.user_id
            WHERE i.id = ANY(%s)
            """,
            (unique_interest_ids,),
        )
        interest_rows = cur.fetchall()

    interests_by_id: dict[int, tuple[str, str, str, datetime, str]] = {
        row[0]: (row[1], row[2], row[3], row[4], row[5]) for row in interest_rows
    }

    results: list[dict[str, Any] | None] = [None] * len(body.items)
    eligible_indices: list[int] = []
    eligible_interest_ids: set[int] = set()

    for idx, item in enumerate(body.items):
        interest_info = interests_by_id.get(item.interest_id)
        if interest_info is None:
            results[idx] = _build_stage2_result(
                interest_id=item.interest_id,
                interest_updated_at=item.interest_updated_at,
                status_value="skipped_stale",
            )
            continue

        _, _, interest_status, db_updated_at, user_status = interest_info
        if (
            interest_status != "active"
            or user_status != "approved"
            or _to_utc(db_updated_at) != _to_utc(item.interest_updated_at)
        ):
            results[idx] = _build_stage2_result(
                interest_id=item.interest_id,
                interest_updated_at=item.interest_updated_at,
                status_value="skipped_stale",
            )
            continue

        eligible_indices.append(idx)
        eligible_interest_ids.add(item.interest_id)

    if eligible_indices:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT interest_id, interest_updated_at, decision, justification
                FROM relevance_evaluations
                WHERE edital_url = %s AND interest_id = ANY(%s)
                """,
                (body.edital_url, sorted(eligible_interest_ids)),
            )
            existing_rows = cur.fetchall()

        existing_by_version: dict[tuple[int, datetime], tuple[str, str]] = {
            (row[0], _to_utc(row[1])): (row[2], row[3]) for row in existing_rows
        }

        indices_by_key: dict[tuple[int, datetime], list[int]] = {}
        candidates: list[Stage2InterestCandidate] = []

        for idx in eligible_indices:
            item = body.items[idx]
            version_key = (item.interest_id, _to_utc(item.interest_updated_at))
            existing_eval = existing_by_version.get(version_key)
            if existing_eval is not None:
                results[idx] = _build_stage2_result(
                    interest_id=item.interest_id,
                    interest_updated_at=item.interest_updated_at,
                    status_value="reused",
                    decision=existing_eval[0],
                    justification=existing_eval[1],
                )
                continue

            if version_key not in indices_by_key:
                title, description, _, _, _ = interests_by_id[item.interest_id]
                candidates.append(
                    Stage2InterestCandidate(
                        interest_id=item.interest_id,
                        interest_updated_at=item.interest_updated_at,
                        title=title,
                        description=description,
                        matched_terms=tuple(item.matched_terms),
                        excerpt=item.excerpt,
                    )
                )
            indices_by_key.setdefault(version_key, []).append(idx)

        if candidates:
            for outcome in iter_stage2_evaluations(
                edital_url=body.edital_url,
                candidates=candidates,
            ):
                version_key = (outcome.interest_id, _to_utc(outcome.interest_updated_at))
                target_indices = indices_by_key[version_key]

                if (
                    outcome.error is not None
                    or outcome.decision is None
                    or outcome.justification is None
                ):
                    err_msg = outcome.error or "Falha ao avaliar relevância semântica."
                    for idx in target_indices:
                        item = body.items[idx]
                        results[idx] = _build_stage2_result(
                            interest_id=item.interest_id,
                            interest_updated_at=item.interest_updated_at,
                            status_value="failed",
                            error=err_msg,
                        )
                    continue

                persisted_decision = outcome.decision
                persisted_justification = outcome.justification
                inserted = None
                persist_failed = False

                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO relevance_evaluations (edital_url, interest_id, interest_updated_at, stage_1_passed, decision, justification)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (edital_url, interest_id, interest_updated_at) DO NOTHING
                            RETURNING id
                            """,
                            (
                                body.edital_url,
                                outcome.interest_id,
                                outcome.interest_updated_at,
                                True,
                                persisted_decision,
                                persisted_justification,
                            ),
                        )
                        inserted = cur.fetchone()
                        if inserted is None:
                            cur.execute(
                                """
                                SELECT decision, justification
                                FROM relevance_evaluations
                                WHERE edital_url = %s
                                  AND interest_id = %s
                                  AND interest_updated_at = %s
                                LIMIT 1
                                """,
                                (
                                    body.edital_url,
                                    outcome.interest_id,
                                    outcome.interest_updated_at,
                                ),
                            )
                            existing_row = cur.fetchone()
                            if existing_row is not None:
                                persisted_decision = existing_row[0]
                                persisted_justification = existing_row[1]
                        conn.commit()
                except Exception as exc:
                    logger.error(
                        "Falha ao persistir avaliação da Etapa 2 para Interesse %s e Edital %s: %s",
                        outcome.interest_id,
                        body.edital_url,
                        exc,
                    )
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    persist_failed = True

                if persist_failed:
                    for idx in target_indices:
                        item = body.items[idx]
                        results[idx] = _build_stage2_result(
                            interest_id=item.interest_id,
                            interest_updated_at=item.interest_updated_at,
                            status_value="failed",
                            error="Falha ao persistir avaliação de relevância no banco de dados.",
                        )
                    continue

                for pos, idx in enumerate(target_indices):
                    item = body.items[idx]
                    item_status = "evaluated" if (inserted is not None and pos == 0) else "reused"
                    results[idx] = _build_stage2_result(
                        interest_id=item.interest_id,
                        interest_updated_at=item.interest_updated_at,
                        status_value=item_status,
                        decision=persisted_decision,
                        justification=persisted_justification,
                    )

    return {
        "edital_url": body.edital_url,
        "results": results,
    }
