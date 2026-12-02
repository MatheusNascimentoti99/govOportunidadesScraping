"""
Testes da fábrica compartilhada de cliente OpenAI-compatível – tests/test_llm_client.py
=====================================================================================
Verifica que `OPENROUTER_API_KEY` e `OPENROUTER_BASE_URL` configuram um único
cliente usado por todos os serviços de IA da API.
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from api.app import (
    edital_summary_service,
    llm_client,
    relevance_evaluation_service,
    triage_terms_service,
)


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


def test_stage2_evaluation_service_uses_shared_client_with_configured_base_url_and_no_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://llm-proxy.example/v1")
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")

    fake_client = MagicMock()
    fake_client.chat.completions.create.return_value = _chat_completion(
        '{"decision": "approved", "justification": "Edital compatível com o Interesse."}'
    )

    candidate = relevance_evaluation_service.Stage2InterestCandidate(
        interest_id=1,
        interest_updated_at=datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc),
        title="Ciência de Dados",
        description="Editais de ciência de dados no setor público.",
        matched_terms=("ciência de dados",),
        excerpt="Edital para contratação de equipe em ciência de dados.",
    )

    with patch(
        "api.app.llm_client.openai.OpenAI", return_value=fake_client
    ) as openai_cls:
        outcomes = list(
            relevance_evaluation_service.iter_stage2_evaluations(
                edital_url="https://oportunidades.sigepe.gov.br/edital/99",
                candidates=[candidate],
            )
        )

    openai_cls.assert_called_once_with(
        api_key="or-test-key",
        base_url="https://llm-proxy.example/v1",
        max_retries=0,
    )
    assert fake_client.chat.completions.create.call_args.kwargs["model"] == "openai/gpt-4o-mini"
    assert len(outcomes) == 1
    assert outcomes[0].decision == "approved"
    assert outcomes[0].justification == "Edital compatível com o Interesse."
    assert outcomes[0].error is None
