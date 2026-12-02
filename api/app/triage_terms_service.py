"""
triage_terms_service.py – Geração automática de termos de triagem via OpenRouter.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import requests

from .schemas import MAX_TRIAGE_TERM_LENGTH, MAX_TRIAGE_TERMS
from .settings import get_openrouter_api_key, get_openrouter_model

logger = logging.getLogger("uvicorn.error")

OPENROUTER_CHAT_COMPLETIONS_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_TIMEOUT_SECONDS = 30

_CODE_FENCE_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_PREFERRED_OBJECT_KEYS = ("triage_terms", "termos_triagem", "termos", "terms", "keywords")

_SYSTEM_PROMPT = (
    "Você é um assistente especializado em triagem de Editais governamentais brasileiros "
    "(como oportunidades do SIGEPE). A partir do título e da descrição de um Interesse do Usuário, "
    "gere uma lista concisa de termos de triagem em português adequados para filtragem rápida por "
    "substring em textos de Editais.\n"
    "Regras:\n"
    "- Retorne APENAS um array JSON válido de strings, sem texto adicional ou explicações.\n"
    "- Inclua entre 5 e 15 termos objetivos (palavras-chave, expressões curtas, siglas ou sinônimos "
    "diretamente relevantes ao Interesse).\n"
    f"- Cada termo deve ter no máximo {MAX_TRIAGE_TERM_LENGTH} caracteres.\n"
    "- Não repita termos nem inclua frases longas ou pontuação desnecessária."
)


class TriageTermsGenerationError(Exception):
    """Erro base para falhas na geração automática de termos de triagem."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class TriageTermsServiceUnavailableError(TriageTermsGenerationError):
    """Serviço de geração automática não configurado (mapeado para HTTP 503)."""


class TriageTermsUpstreamError(TriageTermsGenerationError):
    """Falha de comunicação ou resposta inválida da OpenRouter (mapeado para HTTP 502)."""


def _extract_list_from_parsed(parsed: Any) -> list[Any] | None:
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        for key in _PREFERRED_OBJECT_KEYS:
            candidate = parsed.get(key)
            if isinstance(candidate, list):
                return candidate
        list_values = [value for value in parsed.values() if isinstance(value, list)]
        if len(list_values) == 1:
            return list_values[0]
    return None


def _try_parse_json_candidate(raw_text: str) -> list[Any] | None:
    text = raw_text.strip()
    if not text:
        return None

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None

    if parsed is not None:
        return _extract_list_from_parsed(parsed)

    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            parsed_obj, _ = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        extracted = _extract_list_from_parsed(parsed_obj)
        if extracted is not None:
            return extracted

    return None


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


def _parse_triage_terms_from_content(content: Any) -> list[Any]:
    text = _extract_message_text(content).strip()
    if not text:
        raise TriageTermsUpstreamError(
            "Não foi possível gerar os termos de triagem automaticamente no momento. "
            "Tente novamente ou informe os termos manualmente."
        )

    for match in _CODE_FENCE_PATTERN.finditer(text):
        extracted = _try_parse_json_candidate(match.group(1))
        if extracted is not None:
            return extracted

    extracted = _try_parse_json_candidate(text)
    if extracted is not None:
        return extracted

    raise TriageTermsUpstreamError(
        "Não foi possível interpretar os termos de triagem gerados automaticamente. "
        "Tente novamente ou informe os termos manualmente."
    )


def _normalize_generated_terms(raw_terms: list[Any]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()

    for raw in raw_terms:
        if not isinstance(raw, str):
            continue
        term = " ".join(raw.split())
        if not term:
            continue
        if len(term) > MAX_TRIAGE_TERM_LENGTH:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(term)
        if len(normalized) >= MAX_TRIAGE_TERMS:
            break

    return normalized


def generate_triage_terms(title: str, description: str) -> list[str]:
    """
    Gera e normaliza termos de triagem via OpenRouter a partir do título e da
    descrição em linguagem natural de um Interesse do Usuário.
    """
    api_key = get_openrouter_api_key()
    if not api_key:
        logger.error(
            "OPENROUTER_API_KEY não configurada para geração automática de termos de triagem do Interesse."
        )
        raise TriageTermsServiceUnavailableError(
            "Serviço de geração automática de termos de triagem indisponível no momento. "
            "Tente novamente mais tarde ou informe os termos manualmente."
        )

    model = get_openrouter_model()
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/MatheusNascimentoti99/govOportunidadesScraping",
        "X-Title": "GovOportunidades API",
    }
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Título do Interesse: {title}\n"
                    f"Descrição do Interesse: {description}\n\n"
                    "Retorne o array JSON de termos de triagem."
                ),
            },
        ],
    }

    try:
        response = requests.post(
            OPENROUTER_CHAT_COMPLETIONS_URL,
            headers=headers,
            json=payload,
            timeout=OPENROUTER_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.error("Erro ao consultar OpenRouter para gerar termos de triagem: %s", exc)
        raise TriageTermsUpstreamError(
            "Não foi possível gerar os termos de triagem automaticamente no momento. "
            "Tente novamente ou informe os termos manualmente."
        ) from exc

    try:
        data = response.json()
    except ValueError as exc:
        logger.error("Resposta JSON inválida da OpenRouter ao gerar termos de triagem: %s", exc)
        raise TriageTermsUpstreamError(
            "Não foi possível gerar os termos de triagem automaticamente no momento. "
            "Tente novamente ou informe os termos manualmente."
        ) from exc

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        logger.error("Estrutura inesperada na resposta da OpenRouter ao gerar termos de triagem: %s", exc)
        raise TriageTermsUpstreamError(
            "Não foi possível gerar os termos de triagem automaticamente no momento. "
            "Tente novamente ou informe os termos manualmente."
        ) from exc

    try:
        raw_terms = _parse_triage_terms_from_content(content)
    except TriageTermsUpstreamError:
        logger.error("Conteúdo malformado retornado pela OpenRouter ao gerar termos de triagem.")
        raise

    normalized = _normalize_generated_terms(raw_terms)
    if not normalized:
        logger.error("OpenRouter retornou lista vazia de termos utilizáveis para o Interesse '%s'.", title)
        raise TriageTermsUpstreamError(
            "Não foi possível gerar termos de triagem válidos automaticamente. "
            "Tente novamente ou informe os termos manualmente."
        )

    return normalized
