"""
Testes do Pipeline de Avaliação de Relevância – tests/test_relevance_pipeline.py
================================================================================
Exercita `RelevanceEvaluationPipeline` (`from_crawler`, `open_spider` e `process_item`)
mockando exclusivamente as chamadas HTTP (`requests.get` e `requests.post`) para a API
interna. O crawler não realiza chamadas diretas de IA: a Etapa 2 é delegada à API.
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

API_BASE_URL = "https://fake-api.vercel.app"
EVALUATE_URL = f"{API_BASE_URL}/api/internal/relevance-evaluations/evaluate"
PERSIST_URL = f"{API_BASE_URL}/api/internal/relevance-evaluations"
ACTIVE_INTERESTS_URL = f"{API_BASE_URL}/api/internal/interests/active"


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
        api_base_url=API_BASE_URL,
        api_secret_key="internal-secret-key",
        max_text_length=4000,
        batch_size=5,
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


def _interest(
    interest_id: int,
    *,
    user_id: int = 1,
    title: str = "Interesse",
    description: str = "Descrição do Interesse.",
    triage_terms: list[str] | None = None,
    updated_at: str = "2026-05-01T12:00:00+00:00",
    evaluations: list[dict] | None = None,
) -> dict:
    return {
        "id": interest_id,
        "user_id": user_id,
        "title": title,
        "description": description,
        "triage_terms": triage_terms if triage_terms is not None else ["dados"],
        "updated_at": updated_at,
        "evaluations": evaluations or [],
    }


def _active_interests_payload(*interests: dict) -> dict:
    return {"interests": list(interests), "total": len(interests)}


def _stage2_payload(edital_url: str, results: list[dict]) -> dict:
    return {"edital_url": edital_url, "results": results}


def _stage2_result(
    interest_id: int,
    *,
    status: str,
    decision: str | None = None,
    justification: str | None = None,
    updated_at: str = "2026-05-01T12:00:00+00:00",
    error: str | None = None,
) -> dict:
    return {
        "interest_id": interest_id,
        "interest_updated_at": updated_at,
        "status": status,
        "decision": decision,
        "justification": justification,
        "error": error,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Configuração via from_crawler e carregamento em open_spider
# ─────────────────────────────────────────────────────────────────────────────

def test_from_crawler_reads_settings_and_applies_defaults(monkeypatch: pytest.MonkeyPatch):
    for key in (
        "API_BASE_URL",
        "API_SECRET_KEY",
        "EDITAL_MAX_TEXT_LENGTH",
        "RELEVANCE_EVAL_BATCH_SIZE",
    ):
        monkeypatch.delenv(key, raising=False)

    crawler = MagicMock()
    crawler.settings = Settings(
        {
            "API_BASE_URL": "https://api.exemplo.gov.br/",
            "API_SECRET_KEY": "secret-123",
            "EDITAL_MAX_TEXT_LENGTH": "2500",
            "RELEVANCE_EVAL_BATCH_SIZE": "3",
        }
    )

    p = RelevanceEvaluationPipeline.from_crawler(crawler)
    assert p.api_base_url == "https://api.exemplo.gov.br"
    assert p.api_secret_key == "secret-123"
    assert p.max_text_length == 2500
    assert p.batch_size == 3
    # Nenhuma credencial ou atributo de IA no crawler
    assert not hasattr(p, "openrouter_api_key")
    assert not hasattr(p, "openrouter_model")

    default_crawler = MagicMock()
    default_crawler.settings = Settings(
        {"API_BASE_URL": "https://api.exemplo.gov.br", "API_SECRET_KEY": "secret"}
    )
    defaults = RelevanceEvaluationPipeline.from_crawler(default_crawler)
    assert defaults.max_text_length == 4000
    assert defaults.batch_size == 5


def test_batch_size_is_clamped_to_api_limit():
    p = RelevanceEvaluationPipeline(
        api_base_url=API_BASE_URL,
        api_secret_key="secret",
        batch_size=50,
    )
    assert p.batch_size == RelevanceEvaluationPipeline.MAX_BATCH_SIZE


def test_open_spider_loads_active_interests_and_indexes_evaluations(pipeline, mock_spider):
    api_payload = _active_interests_payload(
        _interest(
            10,
            title="Ciência de Dados",
            description="Projetos de IA no setor público.",
            triage_terms=["inteligência artificial"],
            updated_at="2026-05-01T12:00:00Z",
            evaluations=[
                {
                    "edital_url": "https://oportunidades.sigepe.gov.br/edital/1",
                    "stage_1_passed": True,
                    "decision": "approved",
                    "justification": "Aprovado anteriormente.",
                    "evaluated_at": "2026-05-01T13:00:00Z",
                }
            ],
        )
    )

    with patch("requests.get", return_value=_mock_http_response(api_payload)) as mock_get:
        pipeline.open_spider(mock_spider)

    mock_get.assert_called_once_with(
        ACTIVE_INTERESTS_URL,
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
    unconfigured = RelevanceEvaluationPipeline(api_base_url="", api_secret_key="")
    with patch("requests.get") as mock_get:
        unconfigured.open_spider(mock_spider)
    mock_get.assert_not_called()
    assert unconfigured.active_interests == []
    mock_spider.logger.warning.assert_called_once()

    configured = RelevanceEvaluationPipeline(
        api_base_url=API_BASE_URL,
        api_secret_key="secret",
    )
    with patch("requests.get", side_effect=requests.ConnectionError("API offline")):
        configured.open_spider(mock_spider)
    assert configured.active_interests == []
    mock_spider.logger.error.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Edital com PDF sem texto extraível / texto vazio
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("empty_text", ["", "   \n\t  "])
def test_process_item_discards_empty_text_without_calling_api(
    pipeline,
    mock_spider,
    empty_text: str,
):
    pipeline.active_interests = [_interest(1)]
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
    v1_payload = _active_interests_payload(
        _interest(
            7,
            user_id=2,
            title="Engenharia de Dados",
            description="Editais de arquitetura de dados e analytics.",
            triage_terms=["dados"],
            updated_at="2026-05-01T10:00:00+00:00",
            evaluations=[
                {
                    "edital_url": edital_url,
                    "stage_1_passed": True,
                    "decision": "approved",
                    "justification": "Avaliado na versão v1.",
                    "evaluated_at": "2026-05-01T10:05:00+00:00",
                }
            ],
        )
    )

    with patch("requests.get", return_value=_mock_http_response(v1_payload)):
        pipeline.open_spider(mock_spider)

    item = EditalExtractor(
        url=edital_url,
        text="Edital para contratação de especialista em engenharia de dados no ministério.",
    )

    # Mesma versão v1 -> nenhuma chamada HTTP de avaliação/persistência
    with patch("requests.post") as mock_post:
        result = pipeline.process_item(item, mock_spider)

    assert result is item
    assert result["approved_evaluations"] == []
    assert len(result["existing_approved_evaluations"]) == 1
    mock_post.assert_not_called()

    # Interesse editado -> novo updated_at (v2) sem avaliação prévia para v2
    v2_updated_at = "2026-05-02T15:30:00+00:00"
    v2_payload = _active_interests_payload(
        _interest(
            7,
            user_id=2,
            title="Engenharia de Dados em Saúde",
            description="Exclusivamente projetos de dados na área da saúde.",
            triage_terms=["dados"],
            updated_at=v2_updated_at,
        )
    )
    with patch("requests.get", return_value=_mock_http_response(v2_payload)):
        pipeline.open_spider(mock_spider)

    captured: dict = {}

    def fake_post(url, headers=None, data=None, timeout=None):
        assert url == EVALUATE_URL
        captured.update(json.loads(data))
        return _mock_http_response(
            _stage2_payload(
                edital_url,
                [
                    _stage2_result(
                        7,
                        status="evaluated",
                        decision="rejected",
                        justification="O Edital trata de dados administrativos, não da área da saúde.",
                        updated_at=v2_updated_at,
                    )
                ],
            )
        )

    with patch("requests.post", side_effect=fake_post) as mock_post:
        pipeline.process_item(item, mock_spider)

    mock_post.assert_called_once()
    assert captured["items"] == [
        {
            "interest_id": 7,
            "interest_updated_at": v2_updated_at,
            "matched_terms": ["dados"],
            "excerpt": item["text"],
        }
    ]
    assert (edital_url, 7, v2_updated_at) in pipeline.evaluated_keys


# ─────────────────────────────────────────────────────────────────────────────
# Etapa 1 – Rejeição persistida em lote, sem chamar a Etapa 2
# ─────────────────────────────────────────────────────────────────────────────

def test_stage_1_miss_persists_rejection_without_calling_stage_2(pipeline, mock_spider):
    pipeline.active_interests = [
        _interest(
            11,
            user_id=3,
            title="Energia Solar",
            description="Editais de geração fotovoltaica.",
            triage_terms=["fotovoltaica", "energia solar"],
        ),
        _interest(
            12,
            user_id=3,
            title="Sem Termos",
            description="Interesse sem termos de triagem.",
            triage_terms=["  ", ""],
        ),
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

    # Apenas 1 POST (para persistir as rejeições da Etapa 1); nenhuma chamada de Etapa 2
    mock_post.assert_called_once()
    assert mock_post.call_args.args[0] == PERSIST_URL
    assert mock_post.call_args.kwargs["headers"]["X-API-Key"] == "internal-secret-key"

    body = json.loads(mock_post.call_args.kwargs["data"])
    assert len(body["evaluations"]) == 2
    for ev in body["evaluations"]:
        assert ev["stage_1_passed"] is False
        assert ev["decision"] == "rejected"
        assert ev["justification"] == "Nenhum termo de triagem encontrado no texto do Edital."
    assert result["approved_evaluations"] == []
    assert (item["url"], 11, "2026-05-01T12:00:00+00:00") in pipeline.evaluated_keys
    assert (item["url"], 12, "2026-05-01T12:00:00+00:00") in pipeline.evaluated_keys


# ─────────────────────────────────────────────────────────────────────────────
# Etapa 2 – Montagem de trecho e delegação do julgamento à API interna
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
        _interest(
            21,
            user_id=4,
            title="IA no Setor Público",
            description="Editais de pesquisa e desenvolvimento em inteligência artificial para o governo.",
            triage_terms=[matched_term],
            updated_at="2026-05-03T09:00:00+00:00",
        )
    ]

    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/longo-8000",
        text=long_text,
    )

    captured_payload: dict = {}

    def fake_post(url, headers=None, data=None, timeout=None):
        assert url == EVALUATE_URL
        captured_payload.update(json.loads(data))
        return _mock_http_response(
            _stage2_payload(
                item["url"],
                [
                    _stage2_result(
                        21,
                        status="evaluated",
                        decision="approved",
                        justification="O Edital prevê projeto de inteligência artificial no setor público.",
                        updated_at="2026-05-03T09:00:00+00:00",
                    )
                ],
            )
        )

    with patch("requests.post", side_effect=fake_post) as mock_post:
        result = pipeline.process_item(item, mock_spider)

    mock_post.assert_called_once()
    sent_item = captured_payload["items"][0]
    assert sent_item["matched_terms"] == [matched_term]

    excerpt = sent_item["excerpt"]
    assert len(excerpt) <= 4000
    assert opening_marker in excerpt
    assert distant_context_before in excerpt
    assert matched_term.upper() in excerpt
    assert distant_context_after in excerpt

    assert captured_payload["edital_url"] == item["url"]
    assert result["approved_evaluations"] == [
        {
            "edital_url": item["url"],
            "interest_id": 21,
            "interest_updated_at": "2026-05-03T09:00:00+00:00",
            "stage_1_passed": True,
            "decision": "approved",
            "justification": "O Edital prevê projeto de inteligência artificial no setor público.",
            "user_id": 4,
            "interest_title": "IA no Setor Público",
        }
    ]


def test_build_context_excerpt_respects_custom_small_max_length_and_merges_overlaps():
    p = RelevanceEvaluationPipeline(
        api_base_url=API_BASE_URL,
        api_secret_key="secret",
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
# Fatiamento em lotes da Etapa 2
# ─────────────────────────────────────────────────────────────────────────────

def test_stage_2_splits_approved_pairs_into_configured_batches(mock_spider):
    pipeline = RelevanceEvaluationPipeline(
        api_base_url=API_BASE_URL,
        api_secret_key="internal-secret-key",
        batch_size=5,
    )
    edital_url = "https://oportunidades.sigepe.gov.br/edital/lotes"
    pipeline.active_interests = [
        _interest(index, user_id=10, title=f"Interesse {index}", triage_terms=["dados"])
        for index in range(1, 13)
    ]

    item = EditalExtractor(url=edital_url, text="Edital com dados e analytics para o setor público.")
    batch_sizes: list[int] = []

    def fake_post(url, headers=None, data=None, timeout=None):
        assert url == EVALUATE_URL
        payload = json.loads(data)
        batch_sizes.append(len(payload["items"]))
        results = [
            _stage2_result(
                candidate["interest_id"],
                status="evaluated",
                decision="approved",
                justification="Aprovado no lote.",
                updated_at=candidate["interest_updated_at"],
            )
            for candidate in payload["items"]
        ]
        return _mock_http_response(_stage2_payload(edital_url, results))

    with patch("requests.post", side_effect=fake_post) as mock_post:
        result = pipeline.process_item(item, mock_spider)

    assert batch_sizes == [5, 5, 2]
    assert mock_post.call_count == 3
    assert len(result["approved_evaluations"]) == 12
    for index in range(1, 13):
        assert (edital_url, index, "2026-05-01T12:00:00+00:00") in pipeline.evaluated_keys


# ─────────────────────────────────────────────────────────────────────────────
# Respostas parciais: evaluated / reused / skipped_stale / failed
# ─────────────────────────────────────────────────────────────────────────────

def test_stage_2_handles_mixed_statuses_and_only_caches_successes(pipeline, mock_spider):
    edital_url = "https://oportunidades.sigepe.gov.br/edital/mistos"
    pipeline.active_interests = [
        _interest(1, user_id=10, title="Aprovado agora", triage_terms=["dados"]),
        _interest(2, user_id=11, title="Rejeitado agora", triage_terms=["dados"]),
        _interest(3, user_id=12, title="Aprovado antes", triage_terms=["dados"]),
        _interest(4, user_id=13, title="Desatualizado", triage_terms=["dados"]),
        _interest(5, user_id=14, title="Falhou", triage_terms=["dados"]),
    ]

    item = EditalExtractor(url=edital_url, text="Edital sobre dados e analytics.")
    results = [
        _stage2_result(
            1,
            status="evaluated",
            decision="approved",
            justification="Relevante para dados.",
        ),
        _stage2_result(
            2,
            status="evaluated",
            decision="rejected",
            justification="Não trata de dados.",
        ),
        _stage2_result(
            3,
            status="reused",
            decision="approved",
            justification="Aprovado em execução anterior.",
        ),
        _stage2_result(4, status="skipped_stale"),
        _stage2_result(5, status="failed", error="Timeout ao consultar o serviço de IA."),
    ]

    with patch("requests.post", return_value=_mock_http_response(_stage2_payload(edital_url, results))):
        result = pipeline.process_item(item, mock_spider)

    # evaluated/reused entram no cache (inclusive rejeições)
    for interest_id in (1, 2, 3):
        assert (edital_url, interest_id, "2026-05-01T12:00:00+00:00") in pipeline.evaluated_keys
    # skipped_stale/failed ficam fora do cache para retentativa segura
    assert (edital_url, 4, "2026-05-01T12:00:00+00:00") not in pipeline.evaluated_keys
    assert (edital_url, 5, "2026-05-01T12:00:00+00:00") not in pipeline.evaluated_keys

    assert [ev["interest_id"] for ev in result["approved_evaluations"]] == [1]
    assert [ev["interest_id"] for ev in result["existing_approved_evaluations"]] == [3]
    assert [ev["interest_title"] for ev in result["approved_evaluations"]] == ["Aprovado agora"]

    mock_spider.logger.warning.assert_called_once()
    mock_spider.logger.error.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Falhas HTTP/timeout de um lote não bloqueiam os demais e são retentáveis
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("failure_behavior", ["timeout", "http_500"])
def test_stage_2_batch_failure_is_retry_safe_and_does_not_block_other_batches(
    mock_spider,
    failure_behavior: str,
):
    pipeline = RelevanceEvaluationPipeline(
        api_base_url=API_BASE_URL,
        api_secret_key="internal-secret-key",
        batch_size=3,
    )
    edital_url = "https://oportunidades.sigepe.gov.br/edital/falha-lote"
    pipeline.active_interests = [
        _interest(index, user_id=20, title=f"Interesse {index}", triage_terms=["dados"])
        for index in range(1, 7)
    ]

    item = EditalExtractor(url=edital_url, text="Edital com dados para o setor público.")
    call_count = 0

    def fake_post(url, headers=None, data=None, timeout=None):
        nonlocal call_count
        assert url == EVALUATE_URL
        call_count += 1
        payload = json.loads(data)
        if call_count == 1:
            if failure_behavior == "timeout":
                raise requests.Timeout("API timeout")
            return _mock_http_response({"detail": "erro"}, status_code=500)
        results = [
            _stage2_result(
                candidate["interest_id"],
                status="evaluated",
                decision="approved",
                justification="Aprovado após recuperação.",
                updated_at=candidate["interest_updated_at"],
            )
            for candidate in payload["items"]
        ]
        return _mock_http_response(_stage2_payload(edital_url, results))

    with patch("requests.post", side_effect=fake_post):
        result = pipeline.process_item(item, mock_spider)

    assert call_count == 2
    mock_spider.logger.error.assert_called_once()

    # Primeiro lote (1..3) não entra no cache; segundo lote (4..6) entra normalmente
    for interest_id in (1, 2, 3):
        assert (edital_url, interest_id, "2026-05-01T12:00:00+00:00") not in pipeline.evaluated_keys
    for interest_id in (4, 5, 6):
        assert (edital_url, interest_id, "2026-05-01T12:00:00+00:00") in pipeline.evaluated_keys
    assert [ev["interest_id"] for ev in result["approved_evaluations"]] == [4, 5, 6]


def test_stage_2_incomplete_result_is_not_cached(pipeline, mock_spider):
    edital_url = "https://oportunidades.sigepe.gov.br/edital/incompleto"
    pipeline.active_interests = [_interest(1, user_id=30, title="Dados", triage_terms=["dados"])]
    item = EditalExtractor(url=edital_url, text="Edital sobre dados.")

    results = [
        _stage2_result(1, status="evaluated", decision="approved", justification="   "),
    ]
    with patch("requests.post", return_value=_mock_http_response(_stage2_payload(edital_url, results))):
        result = pipeline.process_item(item, mock_spider)

    assert result["approved_evaluations"] == []
    assert (edital_url, 1, "2026-05-01T12:00:00+00:00") not in pipeline.evaluated_keys
    mock_spider.logger.error.assert_called_once()


def test_missing_api_config_is_retry_safe_and_makes_zero_http_calls(mock_spider):
    p = RelevanceEvaluationPipeline(api_base_url="", api_secret_key="")
    p.active_interests = [
        _interest(41, user_id=7, title="Segurança", triage_terms=["cibersegurança"])
    ]
    item = EditalExtractor(
        url="https://oportunidades.sigepe.gov.br/edital/no-api-key",
        text="Edital para especialistas em cibersegurança governamental.",
    )

    with patch("requests.post") as mock_post:
        result = p.process_item(item, mock_spider)

    assert result is item
    assert result["approved_evaluations"] == []
    mock_post.assert_not_called()
    mock_spider.logger.error.assert_called_once()
    assert (
        "https://oportunidades.sigepe.gov.br/edital/no-api-key",
        41,
        "2026-05-01T12:00:00+00:00",
    ) not in p.evaluated_keys


def test_persistence_api_failure_does_not_crash_or_mark_pairs_as_evaluated(pipeline, mock_spider):
    pipeline.active_interests = [
        _interest(51, user_id=8, title="Cultura", triage_terms=["museu"])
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
        "2026-05-01T12:00:00+00:00",
    ) not in pipeline.evaluated_keys
