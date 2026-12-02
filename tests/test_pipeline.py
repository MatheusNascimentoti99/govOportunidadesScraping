"""
Testes do Pipeline de Notificação Consolidada – tests/test_pipeline.py
======================================================================
Exercita `ConsolidatedNotificationPipeline` (`from_crawler`, `open_spider` e
`process_item`) e sua integração com `RelevanceEvaluationPipeline` mockando
exclusivamente as chamadas HTTP (`requests.get` e `requests.post`).
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from scrapy.settings import Settings

from govoportunidades.items import EditalExtractor
from govoportunidades.pipelines import (
    ConsolidatedNotificationPipeline,
    RelevanceEvaluationPipeline,
)


@pytest.fixture
def pipeline() -> ConsolidatedNotificationPipeline:
    return ConsolidatedNotificationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="test-secret",
        max_text_length=4000,
    )


@pytest.fixture
def mock_spider():
    spider = MagicMock()
    spider.logger = MagicMock()
    return spider


def _mock_http_response(json_data: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(
            f"{status_code} Error", response=resp
        )
    else:
        resp.raise_for_status = MagicMock()
    return resp


def test_from_crawler_reads_settings_and_open_spider_warns_when_unconfigured(
    mock_spider,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.delenv("API_SECRET_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MAX_TEXT_LENGTH", raising=False)

    crawler = MagicMock()
    crawler.settings = Settings(
        {
            "API_BASE_URL": "https://api.exemplo.gov.br/",
            "API_SECRET_KEY": "secret-123",
            "OPENROUTER_MAX_TEXT_LENGTH": "2500",
        }
    )

    configured = ConsolidatedNotificationPipeline.from_crawler(crawler)
    assert configured.api_base_url == "https://api.exemplo.gov.br"
    assert configured.api_secret_key == "secret-123"
    assert configured.max_text_length == 2500

    unconfigured = ConsolidatedNotificationPipeline(api_base_url="", api_secret_key="")
    unconfigured.open_spider(mock_spider)
    mock_spider.logger.warning.assert_called_once()


def test_process_item_skips_when_no_approved_evaluations_or_unconfigured(
    pipeline: ConsolidatedNotificationPipeline,
    mock_spider,
):
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/1",
        text="Edital sem aprovações.",
        approved_evaluations=[],
    )

    with patch("requests.post") as mock_post:
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    mock_post.assert_not_called()

    unconfigured = ConsolidatedNotificationPipeline(api_base_url="", api_secret_key="")
    item_with_approvals = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/1",
        text="Texto do edital.",
        approved_evaluations=[
            {
                "user_id": 1,
                "interest_id": 10,
                "interest_title": "Dados",
                "justification": "Relevante.",
            }
        ],
    )
    with patch("requests.post") as mock_post:
        unconfigured.process_item(item_with_approvals, mock_spider)
    mock_post.assert_not_called()


def test_process_item_consolidates_multiple_approved_interests_per_user(
    pipeline: ConsolidatedNotificationPipeline,
    mock_spider,
):
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/42",
        text="Edital de ciência de dados, IA e gestão pública.",
        summary="",
        approved_evaluations=[
            {
                "edital_url": "https://oportunidades.sigepe.gov.br/edital/42",
                "user_id": 101,
                "interest_id": 1,
                "interest_title": "Ciência de Dados",
                "justification": "Contempla análise estatística e ciência de dados.",
            },
            {
                "edital_url": "https://oportunidades.sigepe.gov.br/edital/42",
                "user_id": 202,
                "interest_id": 3,
                "interest_title": "Gestão Pública",
                "justification": "Projeto voltado à modernização da gestão pública.",
            },
            {
                "edital_url": "https://oportunidades.sigepe.gov.br/edital/42",
                "user_id": 101,
                "interest_id": 2,
                "interest_title": "Inteligência Artificial",
                "justification": "Prevê desenvolvimento de modelos de IA.",
            },
        ],
    )

    with patch(
        "requests.post",
        return_value=_mock_http_response(
            {"status": "queued", "message": "Enfileirada."}, status_code=202
        ),
    ) as mock_post:
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    assert mock_post.call_count == 2

    sent_by_user: dict[int, dict] = {}
    for call in mock_post.call_args_list:
        assert call.args[0] == "https://fake-api.vercel.app/api/internal/notifications/send"
        assert call.kwargs["headers"]["X-API-Key"] == "test-secret"
        payload = json.loads(call.kwargs["data"])
        sent_by_user[payload["user_id"]] = payload

    assert set(sent_by_user.keys()) == {101, 202}
    assert sent_by_user[101]["edital_url"] == "https://oportunidades.sigepe.gov.br/edital/42"
    assert sent_by_user[101]["approved_interests"] == [
        {
            "interest_id": 1,
            "title": "Ciência de Dados",
            "justification": "Contempla análise estatística e ciência de dados.",
        },
        {
            "interest_id": 2,
            "title": "Inteligência Artificial",
            "justification": "Prevê desenvolvimento de modelos de IA.",
        },
    ]
    assert sent_by_user[202]["approved_interests"] == [
        {
            "interest_id": 3,
            "title": "Gestão Pública",
            "justification": "Projeto voltado à modernização da gestão pública.",
        }
    ]


def test_process_item_handles_already_sent_ignored_and_api_errors_without_crashing(
    pipeline: ConsolidatedNotificationPipeline,
    mock_spider,
):
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/77",
        text="Texto do edital.",
        approved_evaluations=[
            {
                "user_id": 1,
                "interest_id": 10,
                "interest_title": "Dados",
                "justification": "Justificativa A.",
            },
            {
                "user_id": 2,
                "interest_id": 20,
                "interest_title": "IA",
                "justification": "Justificativa B.",
            },
            {
                "user_id": 3,
                "interest_id": 30,
                "interest_title": "Segurança",
                "justification": "Justificativa C.",
            },
        ],
    )

    responses = [
        _mock_http_response({"status": "already_sent", "message": "Já enviado"}, 202),
        _mock_http_response({"status": "ignored", "message": "Usuário recusado"}, 202),
        requests.Timeout("API timeout"),
    ]

    with patch("requests.post", side_effect=responses):
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    mock_spider.logger.debug.assert_called_once()
    mock_spider.logger.info.assert_called_once()
    mock_spider.logger.error.assert_called_once()


def test_relevance_pipeline_and_consolidated_notification_pipeline_end_to_end(mock_spider):
    """Garante que múltiplos Interesses aprovados de um mesmo Usuário no RelevanceEvaluationPipeline geram 1 requisição consolidada."""
    edital_url = "https://oportunidades.sigepe.gov.br/edital/e2e-100"
    active_interests_payload = {
        "interests": [
            {
                "id": 10,
                "user_id": 55,
                "title": "Ciência de Dados",
                "description": "Editais de ciência de dados.",
                "triage_terms": ["dados"],
                "updated_at": "2026-05-10T10:00:00+00:00",
                "evaluations": [],
            },
            {
                "id": 11,
                "user_id": 55,
                "title": "Machine Learning",
                "description": "Editais de aprendizado de máquina e IA.",
                "triage_terms": ["inteligência artificial"],
                "updated_at": "2026-05-10T10:00:00+00:00",
                "evaluations": [],
            },
        ],
        "total": 2,
    }

    relevance_pipeline = RelevanceEvaluationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="secret-e2e",
        openrouter_api_key="or-e2e",
    )
    notification_pipeline = ConsolidatedNotificationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="secret-e2e",
    )

    with patch("requests.get", return_value=_mock_http_response(active_interests_payload)):
        relevance_pipeline.open_spider(mock_spider)

    item = EditalExtractor(
        url=edital_url,
        text="Edital para especialistas em dados e inteligência artificial no setor público.",
    )

    notification_calls: list[dict] = []

    def fake_post(url, headers=None, data=None, timeout=None):
        if url == RelevanceEvaluationPipeline.OPENROUTER_URL:
            body = json.loads(data)
            user_prompt = body["messages"][1]["content"]
            if "Ciência de Dados" in user_prompt:
                content = json.dumps(
                    {
                        "decision": "approved",
                        "justification": "Seleciona especialistas em dados.",
                    }
                )
            else:
                content = json.dumps(
                    {
                        "decision": "approved",
                        "justification": "Envolve modelos de inteligência artificial.",
                    }
                )
            return _mock_http_response({"choices": [{"message": {"content": content}}]})
        if url == "https://fake-api.vercel.app/api/internal/relevance-evaluations":
            return _mock_http_response({"saved": 2, "skipped": 0, "total": 2}, 201)
        if url == "https://fake-api.vercel.app/api/internal/notifications/send":
            notification_calls.append(json.loads(data))
            return _mock_http_response({"status": "queued", "message": "Enfileirada."}, 202)
        raise AssertionError(f"URL inesperada: {url}")

    with patch("requests.post", side_effect=fake_post):
        evaluated_item = relevance_pipeline.process_item(item, mock_spider)
        final_item = notification_pipeline.process_item(evaluated_item, mock_spider)

    assert final_item is item
    assert len(notification_calls) == 1
    assert notification_calls[0]["user_id"] == 55
    assert notification_calls[0]["edital_url"] == edital_url
    assert notification_calls[0]["approved_interests"] == [
        {
            "interest_id": 10,
            "title": "Ciência de Dados",
            "justification": "Seleciona especialistas em dados.",
        },
        {
            "interest_id": 11,
            "title": "Machine Learning",
            "justification": "Envolve modelos de inteligência artificial.",
        },
    ]


def test_cross_crawl_consolidation_includes_previously_approved_interest_with_newly_approved_interest(
    mock_spider,
):
    """Se Interesse 10 já foi aprovado em crawl anterior e Interesse 11 é aprovado agora, consolida ambos."""
    edital_url = "https://oportunidades.sigepe.gov.br/edital/cross-crawl"
    active_interests_payload = {
        "interests": [
            {
                "id": 10,
                "user_id": 55,
                "title": "Ciência de Dados",
                "description": "Editais de ciência de dados.",
                "triage_terms": ["dados"],
                "updated_at": "2026-05-10T10:00:00+00:00",
                "evaluations": [
                    {
                        "edital_url": edital_url,
                        "stage_1_passed": True,
                        "decision": "approved",
                        "justification": "Aprovado no crawl anterior.",
                        "evaluated_at": "2026-05-10T10:05:00+00:00",
                    }
                ],
            },
            {
                "id": 11,
                "user_id": 55,
                "title": "Machine Learning",
                "description": "Editais de IA.",
                "triage_terms": ["inteligência artificial"],
                "updated_at": "2026-05-10T10:00:00+00:00",
                "evaluations": [],
            },
        ],
        "total": 2,
    }

    relevance_pipeline = RelevanceEvaluationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="secret-e2e",
        openrouter_api_key="or-e2e",
    )
    notification_pipeline = ConsolidatedNotificationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="secret-e2e",
    )

    with patch("requests.get", return_value=_mock_http_response(active_interests_payload)):
        relevance_pipeline.open_spider(mock_spider)

    item = EditalExtractor(
        url=edital_url,
        text="Edital para especialistas em dados e inteligência artificial.",
    )
    notification_calls: list[dict] = []

    def fake_post(url, headers=None, data=None, timeout=None):
        if url == RelevanceEvaluationPipeline.OPENROUTER_URL:
            return _mock_http_response(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "decision": "approved",
                                        "justification": "Aprovado no crawl atual.",
                                    }
                                )
                            }
                        }
                    ]
                }
            )
        if url == "https://fake-api.vercel.app/api/internal/relevance-evaluations":
            return _mock_http_response({"saved": 1, "skipped": 0, "total": 1}, 201)
        if url == "https://fake-api.vercel.app/api/internal/notifications/send":
            notification_calls.append(json.loads(data))
            return _mock_http_response({"status": "queued", "message": "Enfileirada."}, 202)
        raise AssertionError(f"URL inesperada: {url}")

    with patch("requests.post", side_effect=fake_post):
        evaluated_item = relevance_pipeline.process_item(item, mock_spider)
        notification_pipeline.process_item(evaluated_item, mock_spider)

    assert len(notification_calls) == 1
    assert notification_calls[0]["user_id"] == 55
    assert notification_calls[0]["approved_interests"] == [
        {
            "interest_id": 10,
            "title": "Ciência de Dados",
            "justification": "Aprovado no crawl anterior.",
        },
        {
            "interest_id": 11,
            "title": "Machine Learning",
            "justification": "Aprovado no crawl atual.",
        },
    ]

