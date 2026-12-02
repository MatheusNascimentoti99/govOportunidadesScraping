"""
internal_relevance_routes.py – Endpoints internos para Avaliação de Relevância pelo crawler Scrapy.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from fastapi import APIRouter, Depends, status

from .models import get_db
from .relevance_evaluation_service import (
    Stage2InterestCandidate,
    Stage2LLMOutcome,
    iter_stage2_evaluations,
)
from .routes import verify_api_key
from .schemas import (
    ActiveInterestsResponse,
    ErrorResponse,
    RelevanceDecision,
    RelevanceEvaluationBatchRequest,
    RelevanceEvaluationBatchResponse,
    Stage2EvaluationBatchRequest,
    Stage2EvaluationBatchResponse,
    Stage2EvaluationItemRequest,
    Stage2EvaluationStatus,
    normalize_datetime_utc,
)

internal_relevance_router = APIRouter(
    prefix="/api/internal",
    tags=["Interno - Scraper"],
)

logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class _InterestRecord:
    id: int
    title: str
    description: str
    status: str
    updated_at: datetime
    user_status: str


def _insert_relevance_evaluation(
    cur,
    *,
    edital_url: str,
    interest_id: int,
    interest_updated_at: datetime,
    stage_1_passed: bool,
    decision: RelevanceDecision,
    justification: str,
) -> tuple[Any, ...] | None:
    cur.execute(
        """
        INSERT INTO relevance_evaluations (edital_url, interest_id, interest_updated_at, stage_1_passed, decision, justification)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (edital_url, interest_id, interest_updated_at) DO NOTHING
        RETURNING id
        """,
        (
            edital_url,
            interest_id,
            interest_updated_at,
            stage_1_passed,
            decision,
            justification,
        ),
    )
    return cur.fetchone()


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
                key = (row[0], normalize_datetime_utc(row[1]))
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
        version_key = (interest_id, normalize_datetime_utc(updated_at))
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
            inserted = _insert_relevance_evaluation(
                cur,
                edital_url=item.edital_url,
                interest_id=item.interest_id,
                interest_updated_at=item.interest_updated_at,
                stage_1_passed=item.stage_1_passed,
                decision=item.decision,
                justification=item.justification,
            )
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
    status_value: Stage2EvaluationStatus,
    decision: RelevanceDecision | None = None,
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


def _assign_stage2_results(
    results: list[dict[str, Any] | None],
    items: list[Stage2EvaluationItemRequest],
    target_indices: list[int],
    *,
    status_value: Stage2EvaluationStatus,
    decision: RelevanceDecision | None = None,
    justification: str | None = None,
    error: str | None = None,
) -> None:
    for idx in target_indices:
        item = items[idx]
        results[idx] = _build_stage2_result(
            interest_id=item.interest_id,
            interest_updated_at=item.interest_updated_at,
            status_value=status_value,
            decision=decision,
            justification=justification,
            error=error,
        )


def _fetch_stage2_interests(conn, interest_ids: list[int]) -> dict[int, _InterestRecord]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, i.title, i.description, i.status, i.updated_at, u.status
            FROM interests AS i
            JOIN users AS u ON u.id = i.user_id
            WHERE i.id = ANY(%s)
            """,
            (interest_ids,),
        )
        rows = cur.fetchall()

    return {
        row[0]: _InterestRecord(
            id=row[0],
            title=row[1],
            description=row[2],
            status=row[3],
            updated_at=row[4],
            user_status=row[5],
        )
        for row in rows
    }


def _fetch_existing_evaluations(
    conn,
    *,
    edital_url: str,
    interest_ids: list[int],
) -> dict[tuple[int, datetime], tuple[RelevanceDecision, str]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT interest_id, interest_updated_at, decision, justification
            FROM relevance_evaluations
            WHERE edital_url = %s AND interest_id = ANY(%s)
            """,
            (edital_url, interest_ids),
        )
        rows = cur.fetchall()

    existing: dict[tuple[int, datetime], tuple[RelevanceDecision, str]] = {}
    for row in rows:
        decision: RelevanceDecision = "approved" if row[2] == "approved" else "rejected"
        existing[(row[0], normalize_datetime_utc(row[1]))] = (decision, row[3])
    return existing


def _is_interest_eligible(
    interest: _InterestRecord | None,
    expected_updated_at: datetime,
) -> bool:
    if interest is None:
        return False
    return (
        interest.status == "active"
        and interest.user_status == "approved"
        and normalize_datetime_utc(interest.updated_at) == normalize_datetime_utc(expected_updated_at)
    )


def _persist_stage2_outcome(
    conn,
    *,
    edital_url: str,
    outcome: Stage2LLMOutcome,
) -> tuple[bool, bool, RelevanceDecision, str]:
    """Persiste resultado válido da Etapa 2; retorna `(ok, inserted_new, decision, justification)`."""
    assert outcome.decision is not None and outcome.justification is not None
    persisted_decision: RelevanceDecision = outcome.decision
    persisted_justification = outcome.justification

    try:
        with conn.cursor() as cur:
            inserted = _insert_relevance_evaluation(
                cur,
                edital_url=edital_url,
                interest_id=outcome.interest_id,
                interest_updated_at=outcome.interest_updated_at,
                stage_1_passed=True,
                decision=persisted_decision,
                justification=persisted_justification,
            )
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
                        edital_url,
                        outcome.interest_id,
                        outcome.interest_updated_at,
                    ),
                )
                existing_row = cur.fetchone()
                if existing_row is not None:
                    persisted_decision = (
                        "approved" if existing_row[0] == "approved" else "rejected"
                    )
                    persisted_justification = existing_row[1]
            conn.commit()
        return True, inserted is not None, persisted_decision, persisted_justification
    except Exception as exc:
        logger.error(
            "Falha ao persistir avaliação da Etapa 2 para Interesse %s e Edital %s: %s",
            outcome.interest_id,
            edital_url,
            exc,
        )
        try:
            conn.rollback()
        except Exception:
            pass
        return False, False, persisted_decision, persisted_justification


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
    interests_by_id = _fetch_stage2_interests(conn, unique_interest_ids)

    results: list[dict[str, Any] | None] = [None] * len(body.items)
    eligible_indices: list[int] = []
    eligible_interest_ids: set[int] = set()

    for idx, item in enumerate(body.items):
        interest_info = interests_by_id.get(item.interest_id)
        if not _is_interest_eligible(interest_info, item.interest_updated_at):
            results[idx] = _build_stage2_result(
                interest_id=item.interest_id,
                interest_updated_at=item.interest_updated_at,
                status_value="skipped_stale",
            )
            continue

        eligible_indices.append(idx)
        eligible_interest_ids.add(item.interest_id)

    if eligible_indices:
        existing_by_version = _fetch_existing_evaluations(
            conn,
            edital_url=body.edital_url,
            interest_ids=sorted(eligible_interest_ids),
        )

        indices_by_key: dict[tuple[int, datetime], list[int]] = {}
        candidates: list[Stage2InterestCandidate] = []

        for idx in eligible_indices:
            item = body.items[idx]
            version_key = (item.interest_id, normalize_datetime_utc(item.interest_updated_at))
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
                interest = interests_by_id[item.interest_id]
                candidates.append(
                    Stage2InterestCandidate(
                        interest_id=item.interest_id,
                        interest_updated_at=item.interest_updated_at,
                        title=interest.title,
                        description=interest.description,
                        matched_terms=tuple(item.matched_terms),
                        excerpt=item.excerpt,
                    )
                )
            indices_by_key.setdefault(version_key, []).append(idx)

        for outcome in iter_stage2_evaluations(
            edital_url=body.edital_url,
            candidates=candidates,
        ):
            version_key = (
                outcome.interest_id,
                normalize_datetime_utc(outcome.interest_updated_at),
            )
            target_indices = indices_by_key[version_key]

            if (
                outcome.error is not None
                or outcome.decision is None
                or outcome.justification is None
            ):
                _assign_stage2_results(
                    results,
                    body.items,
                    target_indices,
                    status_value="failed",
                    error=outcome.error or "Falha ao avaliar relevância semântica.",
                )
                continue

            ok, inserted_new, decision, justification = _persist_stage2_outcome(
                conn,
                edital_url=body.edital_url,
                outcome=outcome,
            )
            if not ok:
                _assign_stage2_results(
                    results,
                    body.items,
                    target_indices,
                    status_value="failed",
                    error="Falha ao persistir avaliação de relevância no banco de dados.",
                )
                continue

            if inserted_new:
                first_item = body.items[target_indices[0]]
                results[target_indices[0]] = _build_stage2_result(
                    interest_id=first_item.interest_id,
                    interest_updated_at=first_item.interest_updated_at,
                    status_value="evaluated",
                    decision=decision,
                    justification=justification,
                )
                if len(target_indices) > 1:
                    _assign_stage2_results(
                        results,
                        body.items,
                        target_indices[1:],
                        status_value="reused",
                        decision=decision,
                        justification=justification,
                    )
            else:
                _assign_stage2_results(
                    results,
                    body.items,
                    target_indices,
                    status_value="reused",
                    decision=decision,
                    justification=justification,
                )

    return {
        "edital_url": body.edital_url,
        "results": results,
    }
