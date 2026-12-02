"""
Testes do Pipeline de Avaliação de Relevância – tests/test_relevance_pipeline.py
================================================================================
Exercita `RelevanceEvaluationPipeline` (`from_crawler`, `open_spider` e `process_item`)
mockando exclusivamente as chamadas HTTP (`requests.get` e `requests.post`) para a API
interna e para o OpenRouter.
"""
from __future__ import annotations

import json
import logging
from unittest.mock import MagicMock, patch

import pytest
import requests
from scrapy.exceptions import DropItem
from scrapy.settings import Settings

from govoportunidades.items import EditalExtractor
from govoportunidades.pipelines import RelevanceEvaluationPipeline


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures e helpers
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def mock_spider():
    spider = MagicMock()
    spider.logger = MagicMock()
    return spider


@pytest.fixture
def pipeline():
    return RelevanceEvaluationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="internal-secret-key",
        openrouter_api_key="or-secret-key",
        openrouter_model="deepseek/deepseek-chat-v3-0324:free",
        max_text_length=4000,
    )


def _mock_http_response(json_data: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    if status_code >= 400:
        http_err = requests.HTTPError(f"{status_code} Error", response=resp)
        resp.raise_for_status.side_effect = http_err
    else:
        resp.raise_for_status = MagicMock()
    return resp


def _openrouter_json_response(content: str) -> MagicMock:
    return _mock_http_response(
        {"choices": [{"message": {"content": content}}]},
        status_code=200,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Configuração via from_crawler e carregamento em open_spider
# ─────────────────────────────────────────────────────────────────────────────

def test_from_crawler_reads_settings_and_applies_defaults(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.delenv("API_SECRET_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.delenv("OPENROUTER_MAX_TEXT_LENGTH", raising=False)

    crawler = MagicMock()
    crawler.settings = Settings(
        {
            "API_BASE_URL": "https://api.exemplo.gov.br/",
            "API_SECRET_KEY": "secret-123",
            "OPENROUTER_API_KEY": "sk-or-123",
        }
    )

    p = RelevanceEvaluationPipeline.from_crawler(crawler)
    assert p.api_base_url == "https://api.exemplo.gov.br"
    assert p.api_secret_key == "secret-123"
    assert p.openrouter_api_key == "sk-or-123"
    assert p.openrouter_model == "deepseek/deepseek-chat-v3-0324:free"
    assert p.max_text_length == 4000


def test_open_spider_loads_active_interests_and_indexes_evaluations(pipeline, mock_spider):
    api_payload = {
        "interests": [
            {
                "id": 10,
                "user_id": 1,
                "title": "Ciência de Dados",
                "description": "Projetos de IA no setor público.",
                "triage_terms": ["inteligência artificial"],
                "updated_at": "2026-05-01T12:00:00Z",
                "evaluations": [
                    {
                        "edital_url": "https://oportunidades.sigepe.gov.br/edital/1",
                        "stage_1_passed": True,
                        "decision": "approved",
                        "justification": "Aprovado anteriormente.",
                        "evaluated_at": "2026-05-01T13:00:00Z",
                    }
                ],
            }
        ],
        "total": 1,
    }

    with patch("requests.get", return_value=_mock_http_response(api_payload)) as mock_get:
        pipeline.open_spider(mock_spider)

    mock_get.assert_called_once_with(
        "https://fake-api.vercel.app/api/internal/interests/active",
        headers={"X-API-Key": "internal-secret-key"},
        timeout=30,
    )
    assert len(pipeline.active_interests) == 1
    assert (
        "https://oportunidades.sigepe.gov.br/edital/1",
        10,
        "2026-05-01T12:00:00+00:00",
    ) in pipeline.evaluated_keys


def test_open_spider_skips_without_api_config_and_handles_api_failure(mock_spider):
    unconfigured = RelevanceEvaluationPipeline(
        api_base_url="",
        api_secret_key="",
        openrouter_api_key="or-key",
    )
    with patch("requests.get") as mock_get:
        unconfigured.open_spider(mock_spider)
    mock_get.assert_not_called()
    assert unconfigured.active_interests == []
    mock_spider.logger.warning.assert_called_once()

    configured = RelevanceEvaluationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="secret",
        openrouter_api_key="or-key",
    )
    with patch("requests.get", side_effect=requests.ConnectionError("API offline")):
        configured.open_spider(mock_spider)
    assert configured.active_interests == []
    mock_spider.logger.error.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Edital com PDF sem texto extraível / texto vazio
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("empty_text", ["", "   \n\t  "])
def test_process_item_discards_empty_text_without_calling_openrouter_or_api(
    pipeline,
    mock_spider,
    empty_text: str,
):
    pipeline.active_interests = [
        {
            "id": 1,
            "user_id": 1,
            "title": "IA",
            "description": "Projetos de IA.",
            "triage_terms": ["ia"],
            "updated_at": "2026-05-01T12:00:00+00:00",
            "evaluations": [],
        }
    ]
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/sem-texto",
        text=empty_text,
    )

    with patch("requests.post") as mock_post:
        with pytest.raises(DropItem):
            pipeline.process_item(item, mock_spider)

    mock_post.assert_not_called()
    mock_spider.logger.warning.assert_called_once()


def test_spider_parse_pdf_drops_unextractable_pdf_with_warning(caplog: pytest.LogCaptureFixture):
    """Confirma que EditalSpider.parse_pdf também loga aviso e descarta PDFs sem texto extraível."""
    from govoportunidades.spiders.edital import EditalSpider

    spider = EditalSpider()
    fake_response = MagicMock()
    fake_response.url = "https://oportunidades.sigepe.gov.br/edital/vazio.pdf"
    fake_response.headers = {"Content-Type": b"application/pdf"}
    fake_response.body = b"%PDF-1.4 fake"

    fake_page = MagicMock()
    fake_page.extract_text.return_value = "   "
    fake_pdf = MagicMock()
    fake_pdf.__enter__.return_value.pages = [fake_page]

    with caplog.at_level(logging.WARNING), patch("pdfplumber.open", return_value=fake_pdf):
        results = list(
            spider.parse_pdf(
                fake_response,
                main_url="https://oportunidades.sigepe.gov.br/edital/vazio",
            )
        )

    assert results == []
    assert any("No text extracted from PDF" in record.message for record in caplog.records)


# ─────────────────────────────────────────────────────────────────────────────
# Reaproveitamento por versão (`updated_at`) e reavaliação após edição
# ─────────────────────────────────────────────────────────────────────────────

def test_version_reuse_skips_evaluated_pair_and_reevaluates_when_updated_at_changes(
    pipeline,
    mock_spider,
):
    edital_url = "https://oportunidades.sigepe.gov.br/edital/42"
    v1_payload = {
        "interests": [
            {
                "id": 7,
                "user_id": 2,
                "title": "Engenharia de Dados",
                "description": "Editais de arquitetura de dados e analytics.",
                "triage_terms": ["dados"],
                "updated_at": "2026-05-01T10:00:00+00:00",
                "evaluations": [
                    {
                        "edital_url": edital_url,
                        "stage_1_passed": True,
                        "decision": "approved",
                        "justification": "Avaliado na versão v1.",
                        "evaluated_at": "2026-05-01T10:05:00+00:00",
                    }
                ],
            }
        ],
        "total": 1,
    }

    with patch("requests.get", return_value=_mock_http_response(v1_payload)):
        pipeline.open_spider(mock_spider)

    item = EditalExtractor(
        url=edital_url,
        text="Edital para contratação de especialista em engenharia de dados no ministério.",
    )

    # Mesma versão v1 -> nenhuma chamada ao OpenRouter nem à API de persistência
    with patch("requests.post") as mock_post:
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    assert result["approved_evaluations"] == []
    mock_post.assert_not_called()

    # Interesse editado -> novo updated_at (v2) sem avaliação prévia para v2
    v2_updated_at = "2026-05-02T15:30:00+00:00"
    v2_payload = {
        "interests": [
            {
                "id": 7,
                "user_id": 2,
                "title": "Engenharia de Dados em Saúde",
                "description": "Exclusivamente projetos de dados na área da saúde.",
                "triage_terms": ["dados"],
                "updated_at": v2_updated_at,
                "evaluations": [],
            }
        ],
        "total": 1,
    }
    with patch("requests.get", return_value=_mock_http_response(v2_payload)):
        pipeline.open_spider(mock_spider)

    def fake_post(url, headers=None, data=None, timeout=None):
        if url == RelevanceEvaluationPipeline.OPENROUTER_URL:
            return _openrouter_json_response(
                json.dumps(
                    {
                        "decision": "rejected",
                        "justification": "O Edital trata de dados administrativos, não da área da saúde.",
                    }
                )
            )
        if url == "https://fake-api.vercel.app/api/internal/relevance-evaluations":
            return _mock_http_response({"saved": 1, "skipped": 0, "total": 1}, status_code=201)
        raise AssertionError(f"URL inesperada: {url}")

    with patch("requests.post", side_effect=fake_post) as mock_post:
        pipeline.process_item(item, mock_spider)

    assert mock_post.call_count == 2
    persist_call = mock_post.call_args_list[1]
    assert persist_call.args[0] == "https://fake-api.vercel.app/api/internal/relevance-evaluations"
    persisted_body = json.loads(persist_call.kwargs["data"])
    assert persisted_body["evaluations"] == [
        {
            "edital_url": edital_url,
            "interest_id": 7,
            "interest_updated_at": v2_updated_at,
            "stage_1_passed": True,
            "decision": "rejected",
            "justification": "O Edital trata de dados administrativos, não da área da saúde.",
        }
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Etapa 1 – Rejeição sem chamar OpenRouter
# ─────────────────────────────────────────────────────────────────────────────

def test_stage_1_miss_persists_rejection_without_calling_openrouter(pipeline, mock_spider):
    pipeline.active_interests = [
        {
            "id": 11,
            "user_id": 3,
            "title": "Energia Solar",
            "description": "Editais de geração fotovoltaica.",
            "triage_terms": ["fotovoltaica", "energia solar"],
            "updated_at": "2026-05-01T12:00:00+00:00",
            "evaluations": [],
        },
        {
            "id": 12,
            "user_id": 3,
            "title": "Sem Termos",
            "description": "Interesse sem termos de triagem.",
            "triage_terms": ["  ", ""],
            "updated_at": "2026-05-01T12:00:00+00:00",
            "evaluations": [],
        },
    ]

    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/stage1-miss",
        text="Edital para contratação de analista administrativo e contabilidade pública.",
    )

    with patch(
        "requests.post",
        return_value=_mock_http_response({"saved": 2, "skipped": 0, "total": 2}, status_code=201),
    ) as mock_post:
        result = pipeline.process_item(item, mock_spider)

    # Apenas 1 POST (para a API interna); nenhuma chamada ao OpenRouter
    mock_post.assert_called_once()
    called_url = mock_post.call_args.args[0]
    assert called_url == "https://fake-api.vercel.app/api/internal/relevance-evaluations"
    assert mock_post.call_args.kwargs["headers"]["X-API-Key"] == "internal-secret-key"

    body = json.loads(mock_post.call_args.kwargs["data"])
    assert len(body["evaluations"]) == 2
    for ev in body["evaluations"]:
        assert ev["stage_1_passed"] is False
        assert ev["decision"] == "rejected"
        assert ev["justification"] == "Nenhum termo de triagem encontrado no texto do Edital."
    assert result["approved_evaluations"] == []


# ─────────────────────────────────────────────────────────────────────────────
# Etapa 2 – Montagem de trecho (início + contexto ao redor do termo) e OpenRouter
# ─────────────────────────────────────────────────────────────────────────────

def test_stage_2_builds_bounded_excerpt_with_opening_and_distant_term_context(
    pipeline,
    mock_spider,
):
    opening_marker = "EDITAL DE CHAMAMENTO PÚBLICO Nº 99/2026 - MINISTÉRIO DA GESTÃO."
    distant_context_before = "Anexo Técnico IV - Requisitos Específicos do Projeto: "
    matched_term = "inteligência artificial"
    distant_context_after = " aplicada à automação de processos judiciais federais."

    # Documento de ~10.000 caracteres com termo de triagem apenas próximo ao caractere 8000
    filler_before = "Cláusula administrativa padrão. " * 250  # ~8000 chars
    filler_after = "Disposição final complementar. " * 60
    long_text = (
        opening_marker
        + " "
        + filler_before
        + distant_context_before
        + matched_term.upper()  # testa correspondência case-insensitive
        + distant_context_after
        + " "
        + filler_after
    )
    assert len(long_text) > 9500
    assert long_text.casefold().index(matched_term) > 7500

    pipeline.max_text_length = 4000
    pipeline.active_interests = [
        {
            "id": 21,
            "user_id": 4,
            "title": "IA no Setor Público",
            "description": "Editais de pesquisa e desenvolvimento em inteligência artificial para o governo.",
            "triage_terms": [matched_term],
            "updated_at": "2026-05-03T09:00:00+00:00",
            "evaluations": [],
        }
    ]

    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/longo-8000",
        text=long_text,
    )

    captured_openrouter_payload: dict = {}
    captured_api_payload: dict = {}

    def fake_post(url, headers=None, data=None, timeout=None):
        if url == RelevanceEvaluationPipeline.OPENROUTER_URL:
            captured_openrouter_payload.update(json.loads(data))
            # Também testa parse defensivo de JSON dentro de bloco markdown ```json ... ```
            return _openrouter_json_response(
                '```json\n{"decision": "approved", "justification": "O Edital prevê projeto de inteligência artificial no setor público."}\n```'
            )
        if url == "https://fake-api.vercel.app/api/internal/relevance-evaluations":
            captured_api_payload.update(json.loads(data))
            return _mock_http_response({"saved": 1, "skipped": 0, "total": 1}, status_code=201)
        raise AssertionError(f"URL inesperada: {url}")

    with patch("requests.post", side_effect=fake_post) as mock_post:
        result = pipeline.process_item(item, mock_spider)

    assert mock_post.call_count == 2
    user_message = captured_openrouter_payload["messages"][1]["content"]
    assert "IA no Setor Público" in user_message
    assert "Editais de pesquisa e desenvolvimento em inteligência artificial" in user_message

    # Extrai o trecho do Edital enviado no prompt e verifica limite + abertura + contexto em ~8000
    excerpt = user_message.split("Trecho do Edital:\n", 1)[1]
    assert len(excerpt) <= 4000
    assert opening_marker in excerpt
    assert distant_context_before in excerpt
    assert matched_term.upper() in excerpt
    assert distant_context_after in excerpt

    # Verifica persistência e approved_evaluations anexado ao item
    assert captured_api_payload["evaluations"] == [
        {
            "edital_url": "https://oportunidades.sigepe.gov.br/edital/longo-8000",
            "interest_id": 21,
            "interest_updated_at": "2026-05-03T09:00:00+00:00",
            "stage_1_passed": True,
            "decision": "approved",
            "justification": "O Edital prevê projeto de inteligência artificial no setor público.",
        }
    ]
    assert len(result["approved_evaluations"]) == 1
    assert result["approved_evaluations"][0]["interest_id"] == 21


def test_build_context_excerpt_respects_custom_small_max_length_and_merges_overlaps():
    p = RelevanceEvaluationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="secret",
        openrouter_api_key="or-key",
        max_text_length=600,
    )
    prefix = "INICIO-DO-EDITAL-001 "
    body = ("texto neutro " * 400) + "TERMO_A perto de TERMO_B aqui no meio " + ("fim neutro " * 100)
    full_text = prefix + body

    excerpt = p._build_context_excerpt(full_text, ["termo_a", "termo_b"])
    assert len(excerpt) <= 600
    assert prefix in excerpt
    assert "TERMO_A perto de TERMO_B" in excerpt
    # Termos próximos devem aparecer uma única vez (janelas sobrepostas mescladas)
    assert excerpt.count("TERMO_A perto de TERMO_B") == 1


# ─────────────────────────────────────────────────────────────────────────────
# Falhas do OpenRouter seguras para retentativa (429, timeout, 5xx, JSON inválido)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "failure_behavior",
    [
        "rate_limit_429",
        "server_error_503",
        "timeout",
        "invalid_json",
        "invalid_decision",
        "empty_justification",
    ],
)
def test_openrouter_failure_persists_nothing_for_failed_interest_but_completes_other_interests(
    pipeline,
    mock_spider,
    failure_behavior: str,
):
    pipeline.active_interests = [
        {
            "id": 31,
            "user_id": 5,
            "title": "Interesse que Falha no OpenRouter",
            "description": "Editais de IA.",
            "triage_terms": ["inteligência artificial"],
            "updated_at": "2026-05-04T08:00:00+00:00",
            "evaluations": [],
        },
        {
            "id": 32,
            "user_id": 6,
            "title": "Interesse Rejeitado na Etapa 1",
            "description": "Editais de agricultura familiar.",
            "triage_terms": ["agroecologia"],
            "updated_at": "2026-05-04T08:00:00+00:00",
            "evaluations": [],
        },
    ]

    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/retry-test",
        text="Edital para pesquisa em inteligência artificial aplicada ao setor público.",
    )

    persisted_batches: list[dict] = []

    def fake_post(url, headers=None, data=None, timeout=None):
        if url == RelevanceEvaluationPipeline.OPENROUTER_URL:
            if failure_behavior == "rate_limit_429":
                return _mock_http_response({"error": "rate limited"}, status_code=429)
            if failure_behavior == "server_error_503":
                return _mock_http_response({"error": "upstream down"}, status_code=503)
            if failure_behavior == "timeout":
                raise requests.Timeout("OpenRouter timeout")
            if failure_behavior == "invalid_json":
                return _openrouter_json_response("Não consegui formatar JSON.")
            if failure_behavior == "invalid_decision":
                return _openrouter_json_response(
                    json.dumps({"decision": "talvez", "justification": "Incerto."})
                )
            if failure_behavior == "empty_justification":
                return _openrouter_json_response(
                    json.dumps({"decision": "approved", "justification": "   "})
                )
        if url == "https://fake-api.vercel.app/api/internal/relevance-evaluations":
            persisted_batches.append(json.loads(data))
            return _mock_http_response({"saved": 1, "skipped": 0, "total": 1}, status_code=201)
        raise AssertionError(f"URL inesperada: {url}")

    with patch("requests.post", side_effect=fake_post):
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    mock_spider.logger.error.assert_called_once()

    # Apenas o Interesse 32 (Etapa 1) foi persistido; o Interesse 31 ficou pendente para retentativa
    assert len(persisted_batches) == 1
    saved_evals = persisted_batches[0]["evaluations"]
    assert len(saved_evals) == 1
    assert saved_evals[0]["interest_id"] == 32
    assert saved_evals[0]["stage_1_passed"] is False
    assert saved_evals[0]["decision"] == "rejected"

    # Par com falha NÃO foi marcado como avaliado em memória (permite retentativa)
    assert (
        "https://oportunidades.sigepe.gov.br/edital/retry-test",
        31,
        "2026-05-04T08:00:00+00:00",
    ) not in pipeline.evaluated_keys
    # Par concluído FOI marcado como avaliado em memória
    assert (
        "https://oportunidades.sigepe.gov.br/edital/retry-test",
        32,
        "2026-05-04T08:00:00+00:00",
    ) in pipeline.evaluated_keys


def test_missing_openrouter_api_key_is_retry_safe_and_makes_zero_openrouter_calls(mock_spider):
    p = RelevanceEvaluationPipeline(
        api_base_url="https://fake-api.vercel.app",
        api_secret_key="internal-secret-key",
        openrouter_api_key="",
    )
    p.active_interests = [
        {
            "id": 41,
            "user_id": 7,
            "title": "Segurança",
            "description": "Editais de cibersegurança.",
            "triage_terms": ["cibersegurança"],
            "updated_at": "2026-05-04T10:00:00+00:00",
            "evaluations": [],
        }
    ]
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/no-or-key",
        text="Edital para especialistas em cibersegurança governamental.",
    )

    with patch("requests.post") as mock_post:
        result = p.process_item(item, mock_spider)

    assert result is item
    assert result["approved_evaluations"] == []
    mock_post.assert_not_called()
    mock_spider.logger.error.assert_called_once()
    assert (
        "https://oportunidades.sigepe.gov.br/edital/no-or-key",
        41,
        "2026-05-04T10:00:00+00:00",
    ) not in p.evaluated_keys


def test_persistence_api_failure_does_not_crash_or_mark_pairs_as_evaluated(pipeline, mock_spider):
    pipeline.active_interests = [
        {
            "id": 51,
            "user_id": 8,
            "title": "Cultura",
            "description": "Editais culturais.",
            "triage_terms": ["museu"],
            "updated_at": "2026-05-04T11:00:00+00:00",
            "evaluations": [],
        }
    ]
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/persist-fail",
        text="Edital de infraestrutura rodoviária sem relação com cultura.",
    )

    with patch("requests.post", side_effect=requests.ConnectionError("API indisponível")):
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    assert result["approved_evaluations"] == []
    mock_spider.logger.error.assert_called_once()
    assert (
        "https://oportunidades.sigepe.gov.br/edital/persist-fail",
        51,
        "2026-05-04T11:00:00+00:00",
    ) not in pipeline.evaluated_keys
