"""
llm_client.py – Fábrica compartilhada do cliente compatível com OpenAI.

Centraliza a configuração de acesso ao provedor de IA usado pela API. Todos os
serviços que conversam com modelos (resumo de Edital, geração de termos de
triagem e avaliação semântica) devem obter o cliente por esta fábrica, de modo
que `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL` e `OPENROUTER_MODEL` tenham um
único ponto de configuração.
"""
from __future__ import annotations

import openai

from .settings import get_openrouter_api_key, get_openrouter_base_url


def get_openrouter_client() -> openai.OpenAI:
    """Cria um cliente OpenAI apontado para o endpoint compatível configurado."""
    return openai.OpenAI(
        api_key=get_openrouter_api_key(),
        base_url=get_openrouter_base_url(),
    )
