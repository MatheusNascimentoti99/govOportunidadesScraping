"""
relevance_evaluation_service.py – Julgamento semântico da Etapa 2 via cliente OpenAI-compatível.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
import json
import logging
import re
import time
from typing import Any, Iterator

import openai

from .llm_client import get_openrouter_client
from .schemas import RelevanceDecision
from .settings import (
    get_openrouter_api_key,
    get_openrouter_max_text_length,
    get_openrouter_model,
)

logger = logging.getLogger("uvicorn.error")

STAGE2_MAX_CONCURRENCY = 5
STAGE2_LLM_TIMEOUT_SECONDS = 15.0
STAGE2_BATCH_TIMEOUT_SECONDS = 25.0

_CODE_FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)

_SYSTEM_PROMPT = (
    "Você é um avaliador especializado em Editais e oportunidades do governo brasileiro. "
    "Realize a Avaliação de Relevância comparando o Interesse do Usuário com o trecho do Edital. "
    "Responda EXCLUSIVAMENTE com um JSON válido contendo as chaves "
    '"decision" ("approved" ou "rejected") e "justification" (justificativa objetiva em português). '
    'Use "approved" somente quando o Edital corresponder ao critério do Interesse; '
    'caso contrário, use "rejected".'
)


@dataclass(frozen=True)
class Stage2InterestCandidate:
    """Item elegível para julgamento semântico com metadados autoritativos do banco."""

    interest_id: int
    interest_updated_at: datetime
    title: str
    description: str
    matched_terms: tuple[str, ...]
    excerpt: str


@dataclass(frozen=True)
class Stage2LLMOutcome:
    """Resultado individual produzido por uma chamada ao LLM na Etapa 2."""

    interest_id: int
    interest_updated_at: datetime
    decision: RelevanceDecision | None = None
    justification: str | None = None
    error: str | None = None


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return ""


def _extract_judgment_dict(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    if not text:
        return None

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, dict):
        return parsed

    decoder = json.JSONDecoder()
    first_dict: dict[str, Any] | None = None
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            parsed_obj, _ = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed_obj, dict):
            if "decision" in parsed_obj:
                return parsed_obj
            if first_dict is None:
                first_dict = parsed_obj

    return first_dict


def _parse_stage2_judgment(content: Any) -> tuple[RelevanceDecision, str]:
    """Faz parse defensivo do JSON retornado pelo LLM e valida decisão e justificativa."""
    text = _extract_message_text(content).strip()
    if not text:
        raise ValueError("Resposta vazia do serviço de IA.")

    parsed: dict[str, Any] | None = None
    for match in _CODE_FENCE_PATTERN.finditer(text):
        parsed = _extract_judgment_dict(match.group(1))
        if parsed is not None:
            break

    if parsed is None:
        parsed = _extract_judgment_dict(text)

    if parsed is None:
        raise ValueError("Resposta do serviço de IA não contém um objeto JSON válido.")

    decision_raw = parsed.get("decision")
    if not isinstance(decision_raw, str):
        raise ValueError("Campo 'decision' ausente ou inválido na resposta da IA.")

    normalized_decision = decision_raw.strip().lower()
    if normalized_decision not in {"approved", "rejected"}:
        raise ValueError(f"Decisão inválida retornada pela IA: {decision_raw!r}")

    decision: RelevanceDecision = (
        "approved" if normalized_decision == "approved" else "rejected"
    )

    justification_raw = parsed.get("justification")
    if not isinstance(justification_raw, str) or not justification_raw.strip():
        raise ValueError("Campo 'justification' ausente ou vazio na resposta da IA.")

    return decision, justification_raw.strip()


def _format_llm_exception(exc: Exception) -> str:
    if isinstance(exc, (openai.APITimeoutError, TimeoutError)):
        return "Timeout ao consultar o serviço de IA."
    if isinstance(exc, openai.RateLimitError):
        return "Limite de requisições (rate limit) atingido no serviço de IA."
    if isinstance(exc, openai.APIStatusError):
        return f"Erro HTTP {exc.status_code} ao consultar o serviço de IA."
    if isinstance(exc, (openai.APIConnectionError, ConnectionError)):
        return "Falha de conexão ao consultar o serviço de IA."
    return "Falha inesperada ao consultar o serviço de IA."


def _build_user_prompt(candidate: Stage2InterestCandidate, max_text_length: int) -> str:
    bounded_excerpt = candidate.excerpt[:max_text_length]
    terms_display = ", ".join(candidate.matched_terms) if candidate.matched_terms else "nenhum"
    return (
        "Interesse do Usuário:\n"
        f"- Título: {candidate.title}\n"
        f"- Descrição: {candidate.description}\n"
        f"- Termos de triagem encontrados: {terms_display}\n\n"
        f"Trecho do Edital:\n{bounded_excerpt}"
    )


def _evaluate_candidate_with_client(
    *,
    client: openai.OpenAI,
    model: str,
    max_text_length: int,
    edital_url: str,
    candidate: Stage2InterestCandidate,
    deadline: float,
) -> Stage2LLMOutcome:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        logger.error(
            "Orçamento de tempo do lote esgotado antes de consultar IA na Etapa 2 para Interesse %s e Edital %s.",
            candidate.interest_id,
            edital_url,
        )
        return Stage2LLMOutcome(
            interest_id=candidate.interest_id,
            interest_updated_at=candidate.interest_updated_at,
            error="Timeout ao consultar o serviço de IA.",
        )

    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": _build_user_prompt(candidate, max_text_length)},
            ],
            timeout=min(STAGE2_LLM_TIMEOUT_SECONDS, remaining),
        )
    except Exception as exc:
        logger.error(
            "Falha na Etapa 2 (LLM) para Interesse %s e Edital %s: %s",
            candidate.interest_id,
            edital_url,
            exc,
        )
        return Stage2LLMOutcome(
            interest_id=candidate.interest_id,
            interest_updated_at=candidate.interest_updated_at,
            error=_format_llm_exception(exc),
        )

    try:
        content = resp.choices[0].message.content
    except (IndexError, AttributeError, KeyError, TypeError) as exc:
        logger.error(
            "Estrutura inesperada na resposta da IA na Etapa 2 para Interesse %s e Edital %s: %s",
            candidate.interest_id,
            edital_url,
            exc,
        )
        return Stage2LLMOutcome(
            interest_id=candidate.interest_id,
            interest_updated_at=candidate.interest_updated_at,
            error="Estrutura inesperada na resposta do serviço de IA.",
        )

    try:
        decision, justification = _parse_stage2_judgment(content)
    except ValueError as exc:
        logger.error(
            "Conteúdo JSON inválido na Etapa 2 para Interesse %s e Edital %s: %s",
            candidate.interest_id,
            edital_url,
            exc,
        )
        return Stage2LLMOutcome(
            interest_id=candidate.interest_id,
            interest_updated_at=candidate.interest_updated_at,
            error=str(exc),
        )

    return Stage2LLMOutcome(
        interest_id=candidate.interest_id,
        interest_updated_at=candidate.interest_updated_at,
        decision=decision,
        justification=justification,
    )


def iter_stage2_evaluations(
    *,
    edital_url: str,
    candidates: list[Stage2InterestCandidate],
) -> Iterator[Stage2LLMOutcome]:
    """Avalia candidatos elegíveis em paralelo e produz cada resultado conforme conclui."""
    if not candidates:
        return

    if not get_openrouter_api_key():
        logger.error(
            "OPENROUTER_API_KEY não configurada na API para avaliação semântica do Edital %s.",
            edital_url,
        )
        for candidate in candidates:
            yield Stage2LLMOutcome(
                interest_id=candidate.interest_id,
                interest_updated_at=candidate.interest_updated_at,
                error="OPENROUTER_API_KEY não configurada na API.",
            )
        return

    model = get_openrouter_model()
    max_text_length = get_openrouter_max_text_length()
    client = get_openrouter_client(max_retries=0)
    workers = max(1, min(STAGE2_MAX_CONCURRENCY, len(candidates)))
    deadline = time.monotonic() + STAGE2_BATCH_TIMEOUT_SECONDS

    try:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [
                executor.submit(
                    _evaluate_candidate_with_client,
                    client=client,
                    model=model,
                    max_text_length=max_text_length,
                    edital_url=edital_url,
                    candidate=candidate,
                    deadline=deadline,
                )
                for candidate in candidates
            ]
            for future in as_completed(futures):
                yield future.result()
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
