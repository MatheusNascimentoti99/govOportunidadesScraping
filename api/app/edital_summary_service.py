"""
edital_summary_service.py – Geração de resumo executivo de Edital via OpenRouter.
"""
from __future__ import annotations

import json
import logging

import requests

from .settings import (
    get_openrouter_api_key,
    get_openrouter_max_text_length,
    get_openrouter_model,
)

logger = logging.getLogger("uvicorn.error")

OPENROUTER_CHAT_COMPLETIONS_URL = "https://openrouter.ai/api/v1/chat/completions"

_SUMMARY_SYSTEM_PROMPT = (
    "Você é um assistente especializado em resumo de textos de oportunidades e editais "
    "do governo brasileiro. Resuma o texto do edital de forma "
    "clara e objetiva em português, destacando: objeto da "
    "oportunidade, órgão responsável, local, prazos/datas principais "
    "e requisitos básicos. Máximo 300 palavras. "
    "O texto deve ser formatado de forma limpa para leitura em e-mail."
)


def summarize_edital_with_openrouter(text: str) -> str:
    """Gera resumo executivo do texto do Edital via OpenRouter (best-effort)."""
    api_key = get_openrouter_api_key()
    if not api_key or not text.strip():
        logger.warning(
            "API Key da OpenRouter não configurada ou texto vazio. Resumo não gerado."
        )
        return ""

    truncated_text = text[: get_openrouter_max_text_length()]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/MatheusNascimentoti99/govOportunidadesScraping",
        "X-Title": "GovOportunidades API",
    }
    payload = {
        "model": get_openrouter_model(),
        "messages": [
            {"role": "system", "content": _SUMMARY_SYSTEM_PROMPT},
            {"role": "user", "content": f"Resuma o seguinte edital:\n\n{truncated_text}"},
        ],
    }
    try:
        resp = requests.post(
            OPENROUTER_CHAT_COMPLETIONS_URL,
            headers=headers,
            data=json.dumps(payload),
            timeout=45,
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["choices"][0]["message"]["content"]).strip()
    except Exception as exc:
        logger.error("Erro ao gerar resumo via OpenRouter: %s", exc)
        return ""
