"""
Testes da fábrica compartilhada de cliente OpenAI-compatível – tests/test_llm_client.py
=====================================================================================
Verifica que `OPENROUTER_API_KEY` e `OPENROUTER_BASE_URL` configuram um único
cliente usado por todos os serviços de IA da API.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from api.app import edital_summary_service, llm_client, triage_terms_service


def _chat_completion(content: str) -> MagicMock:
    return MagicMock(choices=[MagicMock(message=MagicMock(content=content))])


def test_get_openrouter_client_uses_env_api_key_and_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://llm-proxy.example/v1")

    with patch("api.app.llm_client.openai.OpenAI") as openai_cls:
        client = llm_client.get_openrouter_client()

    openai_cls.assert_called_once_with(
        api_key="or-test-key",
        base_url="https://llm-proxy.example/v1",
    )
    assert client is openai_cls.return_value


def test_get_openrouter_client_defaults_to_openrouter_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.delenv("OPENROUTER_BASE_URL", raising=False)

    with patch("api.app.llm_client.openai.OpenAI") as openai_cls:
        llm_client.get_openrouter_client()

    assert openai_cls.call_args.kwargs["base_url"] == "https://openrouter.ai/api/v1"


def test_both_ai_services_use_shared_client_with_configured_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://llm-proxy.example/v1")
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")

    fake_client = MagicMock()
    fake_client.chat.completions.create.side_effect = [
        _chat_completion("Resumo executivo do edital."),
        _chat_completion('["obra pública", "licitação"]'),
    ]

    with patch(
        "api.app.llm_client.openai.OpenAI", return_value=fake_client
    ) as openai_cls:
        summary = edital_summary_service.summarize_edital_with_openrouter(
            "Texto do edital."
        )
        terms = triage_terms_service.generate_triage_terms(
            "Obras", "Fiscalização de obras públicas."
        )

    assert summary == "Resumo executivo do edital."
    assert terms == ["obra pública", "licitação"]
    assert openai_cls.call_count == 2
    assert all(
        call.kwargs["base_url"] == "https://llm-proxy.example/v1"
        for call in openai_cls.call_args_list
    )
