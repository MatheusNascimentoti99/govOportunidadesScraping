"""
Testes dos endpoints internos de Avaliação de Relevância – tests/test_relevance_evaluations_api.py
==================================================================================================
Testa schema DDL, autenticação por X-API-Key, filtragem de Interesses ativos de Usuários aprovados,
reaproveitamento por versão (`updated_at`) e persistência idempotente em lote via `TestClient` + `FakeUsersDB`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import threading
import time
from unittest.mock import MagicMock, patch

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from api.app.auth import hash_password
from api.app.models import _ensure_schema
from tests.conftest import FakeUsersDB, login_as
from tests.test_schema_migration import SchemaMigrationFakeConnection

INTERNAL_API_KEY = "test-relevance-internal-secret"
INTERNAL_HEADERS = {"X-API-Key": INTERNAL_API_KEY}


@pytest.fixture(autouse=True)
def configure_internal_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_SECRET_KEY", INTERNAL_API_KEY)


# ─────────────────────────────────────────────────────────────────────────────
# Schema DDL da tabela relevance_evaluations
# ─────────────────────────────────────────────────────────────────────────────

def test_ensure_schema_creates_relevance_evaluations_table_and_index():
    conn = SchemaMigrationFakeConnection(users_table_exists=False)

    _ensure_schema(conn)

    create_evals_sql = next(
        sql
        for sql in conn.executed_sql
        if sql.upper().startswith("CREATE TABLE IF NOT EXISTS RELEVANCE_EVALUATIONS")
    )
    upper_sql = create_evals_sql.upper()
    assert "REFERENCES INTERESTS(ID) ON DELETE CASCADE" in upper_sql
    assert "RELEVANCE_EVALUATIONS_DECISION_CHECK" in upper_sql
    assert "CHECK (DECISION IN ('APPROVED', 'REJECTED'))" in upper_sql
    assert "UNIQUE (EDITAL_URL, INTEREST_ID, INTEREST_UPDATED_AT)" in upper_sql
    assert any(
        "CREATE INDEX IF NOT EXISTS IDX_RELEVANCE_EVALUATIONS_INTEREST_VERSION" in sql.upper()
        for sql in conn.executed_sql
    )


# ─────────────────────────────────────────────────────────────────────────────
# Autenticação X-API-Key nas rotas internas
# ─────────────────────────────────────────────────────────────────────────────

def test_internal_relevance_endpoints_require_valid_api_key(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    # Sem cabeçalho X-API-Key -> 422
    assert client.get("/api/internal/interests/active").status_code == 422
    assert (
        client.post("/api/internal/relevance-evaluations", json={"evaluations": []}).status_code
        == 422
    )

    # X-API-Key inválida -> 403
    wrong_headers = {"X-API-Key": "chave-incorreta"}
    assert client.get("/api/internal/interests/active", headers=wrong_headers).status_code == 403
    assert (
        client.post(
            "/api/internal/relevance-evaluations",
            headers=wrong_headers,
            json={"evaluations": []},
        ).status_code
        == 403
    )

    # API_SECRET_KEY não configurada no servidor -> 503
    monkeypatch.setenv("API_SECRET_KEY", "")
    assert client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS).status_code == 503
    assert (
        client.post(
            "/api/internal/relevance-evaluations",
            headers=INTERNAL_HEADERS,
            json={"evaluations": []},
        ).status_code
        == 503
    )


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/internal/interests/active – filtragem de Usuários e Interesses
# ─────────────────────────────────────────────────────────────────────────────

def test_get_active_interests_returns_only_active_interests_of_approved_users(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    pw_hash = hash_password("senha-segura-123")
    approved_user = fake_db.add_user(
        email="aprovada@gov.br",
        password_hash=pw_hash,
        role="user",
        status="approved",
    )
    pending_user = fake_db.add_user(
        email="pendente@gov.br",
        password_hash=pw_hash,
        role="user",
        status="pending",
    )
    rejected_user = fake_db.add_user(
        email="recusada@gov.br",
        password_hash=pw_hash,
        role="user",
        status="rejected",
    )

    active_approved = fake_db.add_interest(
        user_id=approved_user["id"],
        title="Inteligência Artificial no Setor Público",
        description="Editais sobre projetos de IA e ciência de dados.",
        triage_terms=["inteligência artificial", "dados"],
        status="active",
    )
    fake_db.add_interest(
        user_id=approved_user["id"],
        title="Interesse Pausado",
        description="Não deve ser retornado para o crawler.",
        triage_terms=["pausado"],
        status="paused",
    )
    fake_db.add_interest(
        user_id=pending_user["id"],
        title="Interesse de Usuário Pendente",
        description="Usuário ainda não aprovado.",
        triage_terms=["pendente"],
        status="active",
    )
    fake_db.add_interest(
        user_id=rejected_user["id"],
        title="Interesse de Usuário Recusado",
        description="Usuário com acesso recusado.",
        triage_terms=["recusado"],
        status="active",
    )

    resp = client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS)
    assert resp.status_code == 200
    payload = resp.json()

    assert payload["total"] == 1
    assert len(payload["interests"]) == 1
    interest = payload["interests"][0]
    assert interest["id"] == active_approved["id"]
    assert interest["user_id"] == approved_user["id"]
    assert interest["title"] == "Inteligência Artificial no Setor Público"
    assert interest["description"] == "Editais sobre projetos de IA e ciência de dados."
    assert interest["triage_terms"] == ["inteligência artificial", "dados"]
    assert interest["updated_at"]
    assert interest["evaluations"] == []


# ─────────────────────────────────────────────────────────────────────────────
# Reaproveitamento por versão (`updated_at`) e exclusão de avaliações obsoletas
# ─────────────────────────────────────────────────────────────────────────────

def test_get_active_interests_includes_current_version_evaluations_and_excludes_stale_after_edit(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br", status="approved")

    created = client.post(
        "/api/interests",
        json={
            "title": "Segurança Cibernética",
            "description": "Editais de defesa cibernética e LGPD.",
            "triage_terms": ["cibersegurança", "lgpd"],
        },
    ).json()
    interest_id = created["id"]
    v1_updated_at = created["updated_at"]

    # Persiste Avaliação de Relevância vinculada à versão v1
    post_v1 = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json={
            "evaluations": [
                {
                    "edital_url": "https://oportunidades.sigepe.gov.br/edital/10",
                    "interest_id": interest_id,
                    "interest_updated_at": v1_updated_at,
                    "stage_1_passed": True,
                    "decision": "approved",
                    "justification": "Edital alinhado ao escopo de cibersegurança.",
                }
            ]
        },
    )
    assert post_v1.status_code == 201
    assert post_v1.json() == {"saved": 1, "skipped": 0, "total": 1}

    # Consulta ativa deve retornar a avaliação vigente da versão v1
    active_v1 = client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS).json()
    assert active_v1["total"] == 1
    evals_v1 = active_v1["interests"][0]["evaluations"]
    assert len(evals_v1) == 1
    assert evals_v1[0]["edital_url"] == "https://oportunidades.sigepe.gov.br/edital/10"
    assert evals_v1[0]["stage_1_passed"] is True
    assert evals_v1[0]["decision"] == "approved"
    assert evals_v1[0]["justification"] == "Edital alinhado ao escopo de cibersegurança."
    assert evals_v1[0]["evaluated_at"]

    # Usuário edita o Interesse -> updated_at avança para versão v2
    edited = client.put(
        f"/api/interests/{interest_id}",
        json={
            "title": "Segurança Cibernética em Nuvem",
            "description": "Editais específicos de segurança em nuvem governamental.",
            "triage_terms": ["nuvem", "cibersegurança"],
        },
    ).json()
    v2_updated_at = edited["updated_at"]
    assert v2_updated_at != v1_updated_at

    # Avaliação da versão anterior (v1) NÃO deve aparecer na consulta da versão v2
    active_v2_before = client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS).json()
    assert active_v2_before["total"] == 1
    assert active_v2_before["interests"][0]["updated_at"] == v2_updated_at
    assert active_v2_before["interests"][0]["evaluations"] == []

    # Persiste nova avaliação para o mesmo Edital na versão v2
    post_v2 = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json={
            "evaluations": [
                {
                    "edital_url": "https://oportunidades.sigepe.gov.br/edital/10",
                    "interest_id": interest_id,
                    "interest_updated_at": v2_updated_at,
                    "stage_1_passed": True,
                    "decision": "rejected",
                    "justification": "Não trata de segurança em nuvem governamental.",
                }
            ]
        },
    )
    assert post_v2.status_code == 201
    assert post_v2.json() == {"saved": 1, "skipped": 0, "total": 1}

    # Agora retorna apenas a avaliação da versão v2
    active_v2_after = client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS).json()
    evals_v2 = active_v2_after["interests"][0]["evaluations"]
    assert len(evals_v2) == 1
    assert evals_v2[0]["decision"] == "rejected"
    assert evals_v2[0]["justification"] == "Não trata de segurança em nuvem governamental."


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/internal/relevance-evaluations – unicidade e validação de payload
# ─────────────────────────────────────────────────────────────────────────────

def test_post_relevance_evaluations_enforces_uniqueness_without_failing_on_duplicates(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = fake_db.add_user(
        email="analista@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    interest = fake_db.add_interest(
        user_id=user["id"],
        title="Saúde Digital",
        description="Editais para sistemas do SUS e prontuário eletrônico.",
        triage_terms=["sus", "saúde digital"],
        status="active",
    )
    version_ts = interest["updated_at"].isoformat()

    batch = {
        "evaluations": [
            {
                "edital_url": "https://oportunidades.sigepe.gov.br/edital/100",
                "interest_id": interest["id"],
                "interest_updated_at": version_ts,
                "stage_1_passed": True,
                "decision": "approved",
                "justification": "Edital de prontuário eletrônico do SUS.",
            },
            {
                "edital_url": "https://oportunidades.sigepe.gov.br/edital/101",
                "interest_id": interest["id"],
                "interest_updated_at": version_ts,
                "stage_1_passed": False,
                "decision": "rejected",
                "justification": "Nenhum termo de triagem encontrado no texto do Edital.",
            },
        ]
    }

    first_resp = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json=batch,
    )
    assert first_resp.status_code == 201
    assert first_resp.json() == {"saved": 2, "skipped": 0, "total": 2}
    assert len(fake_db.relevance_evaluations) == 2

    # Reenvio idêntico não cria duplicatas nem falha
    dup_resp = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json=batch,
    )
    assert dup_resp.status_code == 201
    assert dup_resp.json() == {"saved": 0, "skipped": 2, "total": 2}
    assert len(fake_db.relevance_evaluations) == 2

    # Mesmo par (edital_url, interest_id) com timestamp diferente é aceito como nova versão
    newer_ts = (interest["updated_at"] + timedelta(seconds=5)).isoformat()
    newer_resp = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json={
            "evaluations": [
                {
                    "edital_url": "https://oportunidades.sigepe.gov.br/edital/100",
                    "interest_id": interest["id"],
                    "interest_updated_at": newer_ts,
                    "stage_1_passed": True,
                    "decision": "rejected",
                    "justification": "Critério alterado na nova versão do Interesse.",
                }
            ]
        },
    )
    assert newer_resp.status_code == 201
    assert newer_resp.json() == {"saved": 1, "skipped": 0, "total": 1}
    assert len(fake_db.relevance_evaluations) == 3


@pytest.mark.parametrize("invalid_decision", ["maybe", "pending", "", "APPROVED"])
def test_post_relevance_evaluations_rejects_invalid_decision_with_422(
    client: TestClient,
    invalid_decision: str,
):
    resp = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json={
            "evaluations": [
                {
                    "edital_url": "https://oportunidades.sigepe.gov.br/edital/200",
                    "interest_id": 1,
                    "interest_updated_at": datetime.now(timezone.utc).isoformat(),
                    "stage_1_passed": True,
                    "decision": invalid_decision,
                    "justification": "Justificativa qualquer.",
                }
            ]
        },
    )
    assert resp.status_code == 422


def test_post_relevance_evaluations_rejects_blank_edital_url_with_422(client: TestClient):
    resp = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json={
            "evaluations": [
                {
                    "edital_url": "   ",
                    "interest_id": 1,
                    "interest_updated_at": datetime.now(timezone.utc).isoformat(),
                    "stage_1_passed": False,
                    "decision": "rejected",
                    "justification": "URL em branco.",
                }
            ]
        },
    )
    assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/internal/relevance-evaluations/evaluate – Etapa 2 em lote
# ─────────────────────────────────────────────────────────────────────────────

def _valid_stage2_item(
    *,
    interest_id: int = 1,
    interest_updated_at: str | None = None,
    matched_terms: list[str] | None = None,
    excerpt: str = "Trecho relevante do edital sobre inovação pública.",
) -> dict:
    return {
        "interest_id": interest_id,
        "interest_updated_at": interest_updated_at or datetime.now(timezone.utc).isoformat(),
        "matched_terms": ["inovação"] if matched_terms is None else matched_terms,
        "excerpt": excerpt,
    }


def test_stage2_evaluate_requires_valid_api_key(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    payload = {
        "edital_url": "https://oportunidades.sigepe.gov.br/edital/auth-check",
        "items": [_valid_stage2_item()],
    }

    # Sem cabeçalho X-API-Key -> 422
    assert (
        client.post("/api/internal/relevance-evaluations/evaluate", json=payload).status_code
        == 422
    )

    # X-API-Key inválida -> 403
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers={"X-API-Key": "chave-incorreta"},
            json=payload,
        ).status_code
        == 403
    )

    # API_SECRET_KEY não configurada -> 503
    monkeypatch.setenv("API_SECRET_KEY", "")
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json=payload,
        ).status_code
        == 503
    )


def test_stage2_evaluate_validates_batch_bounds_and_required_fields(client: TestClient):
    edital_url = "https://oportunidades.sigepe.gov.br/edital/validacao"

    # Lote vazio -> 422
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": []},
        ).status_code
        == 422
    )

    # Lote acima do máximo permitido (11 > 10) -> 422
    oversized_items = [_valid_stage2_item(interest_id=i) for i in range(1, 12)]
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": oversized_items},
        ).status_code
        == 422
    )

    # edital_url em branco -> 422
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": "   ", "items": [_valid_stage2_item()]},
        ).status_code
        == 422
    )

    # excerpt em branco -> 422
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": [_valid_stage2_item(excerpt="   ")]},
        ).status_code
        == 422
    )

    # interest_id inválido (< 1) -> 422
    assert (
        client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": [_valid_stage2_item(interest_id=0)]},
        ).status_code
        == 422
    )


def test_stage2_evaluate_returns_skipped_stale_for_missing_paused_unapproved_or_stale_version(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    pw_hash = hash_password("senha-segura-123")
    approved_user = fake_db.add_user(
        email="aprovada-stage2@gov.br",
        password_hash=pw_hash,
        role="user",
        status="approved",
    )
    pending_user = fake_db.add_user(
        email="pendente-stage2@gov.br",
        password_hash=pw_hash,
        role="user",
        status="pending",
    )
    rejected_user = fake_db.add_user(
        email="recusada-stage2@gov.br",
        password_hash=pw_hash,
        role="user",
        status="rejected",
    )

    paused_interest = fake_db.add_interest(
        user_id=approved_user["id"],
        title="Interesse Pausado",
        description="Não deve chamar IA.",
        triage_terms=["ia"],
        status="paused",
    )
    pending_user_interest = fake_db.add_interest(
        user_id=pending_user["id"],
        title="Usuário Pendente",
        description="Não deve chamar IA.",
        triage_terms=["ia"],
        status="active",
    )
    rejected_user_interest = fake_db.add_interest(
        user_id=rejected_user["id"],
        title="Usuário Recusado",
        description="Não deve chamar IA.",
        triage_terms=["ia"],
        status="active",
    )
    edited_interest = fake_db.add_interest(
        user_id=approved_user["id"],
        title="Interesse Editado",
        description="Versão antiga tinha avaliação, mas foi editado.",
        triage_terms=["dados"],
        status="active",
    )
    stale_v1_updated_at = edited_interest["updated_at"]
    edital_url = "https://oportunidades.sigepe.gov.br/edital/stale-check"

    # Avaliação existente na versão v1; depois o Interesse avança para v2
    fake_db.add_relevance_evaluation(
        edital_url=edital_url,
        interest_id=edited_interest["id"],
        interest_updated_at=stale_v1_updated_at,
        stage_1_passed=True,
        decision="approved",
        justification="Avaliação antiga da v1.",
    )
    edited_interest["updated_at"] = stale_v1_updated_at + timedelta(seconds=10)

    initial_eval_count = len(fake_db.relevance_evaluations)

    items = [
        _valid_stage2_item(interest_id=99999),
        _valid_stage2_item(
            interest_id=paused_interest["id"],
            interest_updated_at=paused_interest["updated_at"].isoformat(),
        ),
        _valid_stage2_item(
            interest_id=pending_user_interest["id"],
            interest_updated_at=pending_user_interest["updated_at"].isoformat(),
        ),
        _valid_stage2_item(
            interest_id=rejected_user_interest["id"],
            interest_updated_at=rejected_user_interest["updated_at"].isoformat(),
        ),
        _valid_stage2_item(
            interest_id=edited_interest["id"],
            interest_updated_at=stale_v1_updated_at.isoformat(),
        ),
    ]

    with patch("api.app.llm_client.openai.OpenAI") as openai_cls:
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": items},
        )

    assert resp.status_code == 200
    openai_cls.assert_not_called()
    assert len(fake_db.relevance_evaluations) == initial_eval_count

    data = resp.json()
    assert data["edital_url"] == edital_url
    assert len(data["results"]) == 5
    expected_ids = [
        99999,
        paused_interest["id"],
        pending_user_interest["id"],
        rejected_user_interest["id"],
        edited_interest["id"],
    ]
    assert [r["interest_id"] for r in data["results"]] == expected_ids
    for result in data["results"]:
        assert result["status"] == "skipped_stale"
        assert result["decision"] is None
        assert result["justification"] is None
        assert result["error"] is None


def test_stage2_evaluate_reuses_existing_evaluation_without_calling_llm_with_utc_normalization(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = fake_db.add_user(
        email="reuso-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    interest_a = fake_db.add_interest(
        user_id=user["id"],
        title="Ciência de Dados",
        description="Editais de ciência de dados.",
        triage_terms=["dados"],
        status="active",
    )
    interest_b = fake_db.add_interest(
        user_id=user["id"],
        title="Governo Digital",
        description="Editais de transformação digital.",
        triage_terms=["governo digital"],
        status="active",
    )
    edital_url = "https://oportunidades.sigepe.gov.br/edital/reuso-check"

    # Pré-semeia uma avaliação pelo endpoint existente POST /api/internal/relevance-evaluations
    seed_resp = client.post(
        "/api/internal/relevance-evaluations",
        headers=INTERNAL_HEADERS,
        json={
            "evaluations": [
                {
                    "edital_url": edital_url,
                    "interest_id": interest_a["id"],
                    "interest_updated_at": interest_a["updated_at"].isoformat(),
                    "stage_1_passed": True,
                    "decision": "approved",
                    "justification": "Já avaliado anteriormente na Etapa 2.",
                }
            ]
        },
    )
    assert seed_resp.status_code == 201

    # E outra avaliação diretamente persistida como rejeitada
    fake_db.add_relevance_evaluation(
        edital_url=edital_url,
        interest_id=interest_b["id"],
        interest_updated_at=interest_b["updated_at"],
        stage_1_passed=True,
        decision="rejected",
        justification="Rejeitado na avaliação anterior.",
    )

    brt = timezone(timedelta(hours=-3))
    updated_a_brt = interest_a["updated_at"].astimezone(brt).isoformat()
    updated_b_utc = interest_b["updated_at"].astimezone(timezone.utc).isoformat()

    with patch("api.app.llm_client.openai.OpenAI") as openai_cls:
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={
                "edital_url": edital_url,
                "items": [
                    _valid_stage2_item(
                        interest_id=interest_a["id"],
                        interest_updated_at=updated_a_brt,
                    ),
                    _valid_stage2_item(
                        interest_id=interest_b["id"],
                        interest_updated_at=updated_b_utc,
                    ),
                ],
            },
        )

    assert resp.status_code == 200
    openai_cls.assert_not_called()
    assert len(fake_db.relevance_evaluations) == 2

    data = resp.json()
    assert data["edital_url"] == edital_url
    assert len(data["results"]) == 2

    first, second = data["results"]
    assert first["interest_id"] == interest_a["id"]
    assert first["status"] == "reused"
    assert first["decision"] == "approved"
    assert first["justification"] == "Já avaliado anteriormente na Etapa 2."
    assert first["error"] is None

    assert second["interest_id"] == interest_b["id"]
    assert second["status"] == "reused"
    assert second["decision"] == "rejected"
    assert second["justification"] == "Rejeitado na avaliação anterior."
    assert second["error"] is None


def test_stage2_evaluate_runs_eligible_items_in_parallel_and_persists_immediately(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("OPENROUTER_MAX_TEXT_LENGTH", "120")

    user = fake_db.add_user(
        email="paralelo-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    interest_ai = fake_db.add_interest(
        user_id=user["id"],
        title="Inteligência Artificial no Setor Público",
        description="Critério oficial do banco sobre projetos de IA e aprendizado de máquina.",
        triage_terms=["inteligência artificial"],
        status="active",
    )
    interest_solar = fake_db.add_interest(
        user_id=user["id"],
        title="Energia Solar Fotovoltaica",
        description="Critério oficial do banco sobre usinas fotovoltaicas.",
        triage_terms=["energia solar"],
        status="active",
    )

    edital_url = "https://oportunidades.sigepe.gov.br/edital/paralelo-1"
    oversized_excerpt = "TRECHO_INICIAL " + ("X" * 500) + " FIM_EXCESSIVO"
    short_excerpt = "Edital menciona energia solar apenas em cláusula predial genérica."

    barrier = threading.Barrier(2, timeout=2.0)
    captured_prompts: dict[str, str] = {}
    prompts_lock = threading.Lock()

    def fake_create(**kwargs):
        barrier.wait()
        user_content = kwargs["messages"][1]["content"]
        with prompts_lock:
            if "Inteligência Artificial no Setor Público" in user_content:
                captured_prompts["ai"] = user_content
                return MagicMock(
                    choices=[
                        MagicMock(
                            message=MagicMock(
                                content=(
                                    '```json\n'
                                    '{"decision": "approved", "justification": "Edital alinhado com projetos de IA."}\n'
                                    '```'
                                )
                            )
                        )
                    ]
                )
            captured_prompts["solar"] = user_content
            return MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=(
                                "<think>Avaliando o contexto do edital...</think>\n"
                                '{"decision": "rejected", "justification": "Sem aderência direta a usinas fotovoltaicas."}'
                            )
                        )
                    )
                ]
            )

    fake_client = MagicMock()
    fake_client.chat.completions.create.side_effect = fake_create

    payload = {
        "edital_url": edital_url,
        "items": [
            _valid_stage2_item(
                interest_id=interest_ai["id"],
                interest_updated_at=interest_ai["updated_at"].isoformat(),
                matched_terms=["inteligência artificial", "ia"],
                excerpt=oversized_excerpt,
            ),
            _valid_stage2_item(
                interest_id=interest_solar["id"],
                interest_updated_at=interest_solar["updated_at"].isoformat(),
                matched_terms=["energia solar"],
                excerpt=short_excerpt,
            ),
        ],
    }

    with patch("api.app.llm_client.openai.OpenAI", return_value=fake_client):
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json=payload,
        )

    assert resp.status_code == 200
    assert fake_client.chat.completions.create.call_count == 2

    # Garante fonte única de verdade do banco e teto defensivo OPENROUTER_MAX_TEXT_LENGTH
    ai_prompt = captured_prompts["ai"]
    assert "Critério oficial do banco sobre projetos de IA e aprendizado de máquina." in ai_prompt
    assert "inteligência artificial, ia" in ai_prompt
    ai_excerpt_sent = ai_prompt.split("Trecho do Edital:\n", 1)[1]
    assert len(ai_excerpt_sent) <= 120
    assert "FIM_EXCESSIVO" not in ai_excerpt_sent

    solar_prompt = captured_prompts["solar"]
    assert "Critério oficial do banco sobre usinas fotovoltaicas." in solar_prompt

    data = resp.json()
    assert data["edital_url"] == edital_url
    assert len(data["results"]) == 2
    res_ai, res_solar = data["results"]

    assert res_ai["interest_id"] == interest_ai["id"]
    assert res_ai["status"] == "evaluated"
    assert res_ai["decision"] == "approved"
    assert res_ai["justification"] == "Edital alinhado com projetos de IA."
    assert res_ai["error"] is None

    assert res_solar["interest_id"] == interest_solar["id"]
    assert res_solar["status"] == "evaluated"
    assert res_solar["decision"] == "rejected"
    assert res_solar["justification"] == "Sem aderência direta a usinas fotovoltaicas."
    assert res_solar["error"] is None

    # Verifica persistência com stage_1_passed=True pela interface pública GET /api/internal/interests/active
    active_resp = client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS)
    assert active_resp.status_code == 200
    by_id = {entry["id"]: entry for entry in active_resp.json()["interests"]}
    assert by_id[interest_ai["id"]]["evaluations"][0]["stage_1_passed"] is True
    assert by_id[interest_ai["id"]]["evaluations"][0]["decision"] == "approved"
    assert by_id[interest_solar["id"]]["evaluations"][0]["stage_1_passed"] is True
    assert by_id[interest_solar["id"]]["evaluations"][0]["decision"] == "rejected"

    # Rechamada idêntica não aciona LLM e retorna reused
    with patch("api.app.llm_client.openai.OpenAI") as openai_cls_second:
        reused_resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json=payload,
        )
    assert reused_resp.status_code == 200
    openai_cls_second.assert_not_called()
    assert [r["status"] for r in reused_resp.json()["results"]] == ["reused", "reused"]


def test_stage2_evaluate_deduplicates_identical_items_within_same_batch(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = fake_db.add_user(
        email="dedup-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    interest = fake_db.add_interest(
        user_id=user["id"],
        title="Governança de Dados",
        description="Editais de governança e LGPD.",
        triage_terms=["lgpd"],
        status="active",
    )
    edital_url = "https://oportunidades.sigepe.gov.br/edital/dedup-lote"

    fake_client = MagicMock()
    fake_client.chat.completions.create.return_value = MagicMock(
        choices=[
            MagicMock(
                message=MagicMock(
                    content=json.dumps(
                        {
                            "decision": "approved",
                            "justification": "Trata diretamente de adequação à LGPD.",
                        }
                    )
                )
            )
        ]
    )

    item = _valid_stage2_item(
        interest_id=interest["id"],
        interest_updated_at=interest["updated_at"].isoformat(),
        matched_terms=["lgpd"],
        excerpt="Edital para consultoria de governança de dados e LGPD.",
    )

    with patch("api.app.llm_client.openai.OpenAI", return_value=fake_client):
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": [item, item]},
        )

    assert resp.status_code == 200
    assert fake_client.chat.completions.create.call_count == 1
    assert len(fake_db.relevance_evaluations) == 1

    results = resp.json()["results"]
    assert len(results) == 2
    assert results[0]["status"] == "evaluated"
    assert results[1]["status"] == "reused"
    assert results[0]["decision"] == results[1]["decision"] == "approved"
    assert (
        results[0]["justification"]
        == results[1]["justification"]
        == "Trata diretamente de adequação à LGPD."
    )


@pytest.mark.parametrize(
    ("failure_behavior", "expected_error_fragment"),
    [
        ("rate_limit_429", "rate limit"),
        ("timeout", "Timeout"),
        ("connection_error", "conexão"),
        ("server_error_503", "Erro HTTP 503"),
        ("invalid_json", "JSON"),
        ("non_object_json", "JSON"),
        ("invalid_decision", "Decisão inválida"),
        ("empty_justification", "justification"),
        ("unexpected_response_shape", "Estrutura inesperada"),
    ],
)
def test_stage2_evaluate_isolates_llm_failures_and_returns_failed_without_persisting(
    client: TestClient,
    fake_db: FakeUsersDB,
    failure_behavior: str,
    expected_error_fragment: str,
):
    user = fake_db.add_user(
        email="falha-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    failing_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Interesse que Falha",
        description="Editais de IA.",
        triage_terms=["ia"],
        status="active",
    )
    ok_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Interesse que Funciona",
        description="Editais de nuvem.",
        triage_terms=["nuvem"],
        status="active",
    )
    edital_url = f"https://oportunidades.sigepe.gov.br/edital/falha-{failure_behavior}"
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")

    def fake_create(**kwargs):
        user_content = kwargs["messages"][1]["content"]
        if "Interesse que Funciona" in user_content:
            return MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps(
                                {
                                    "decision": "approved",
                                    "justification": "Contempla infraestrutura em nuvem.",
                                }
                            )
                        )
                    )
                ]
            )

        if failure_behavior == "rate_limit_429":
            resp_429 = httpx.Response(429, request=req)
            raise openai.RateLimitError("rate limited", response=resp_429, body=None)
        if failure_behavior == "timeout":
            raise openai.APITimeoutError(request=req)
        if failure_behavior == "connection_error":
            raise openai.APIConnectionError(message="network down", request=req)
        if failure_behavior == "server_error_503":
            resp_503 = httpx.Response(503, request=req)
            raise openai.APIStatusError("upstream unavailable", response=resp_503, body=None)
        if failure_behavior == "invalid_json":
            return MagicMock(
                choices=[MagicMock(message=MagicMock(content="Não consegui formatar JSON."))]
            )
        if failure_behavior == "non_object_json":
            return MagicMock(choices=[MagicMock(message=MagicMock(content='["approved"]'))])
        if failure_behavior == "invalid_decision":
            return MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps({"decision": "talvez", "justification": "Incerto."})
                        )
                    )
                ]
            )
        if failure_behavior == "empty_justification":
            return MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps({"decision": "approved", "justification": "   "})
                        )
                    )
                ]
            )
        if failure_behavior == "unexpected_response_shape":
            return MagicMock(choices=[])
        raise AssertionError(f"Comportamento inesperado: {failure_behavior}")

    fake_client = MagicMock()
    fake_client.chat.completions.create.side_effect = fake_create

    with patch("api.app.llm_client.openai.OpenAI", return_value=fake_client):
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={
                "edital_url": edital_url,
                "items": [
                    _valid_stage2_item(
                        interest_id=failing_interest["id"],
                        interest_updated_at=failing_interest["updated_at"].isoformat(),
                    ),
                    _valid_stage2_item(
                        interest_id=ok_interest["id"],
                        interest_updated_at=ok_interest["updated_at"].isoformat(),
                    ),
                ],
            },
        )

    assert resp.status_code == 200
    data = resp.json()
    failed_res, ok_res = data["results"]

    assert failed_res["interest_id"] == failing_interest["id"]
    assert failed_res["status"] == "failed"
    assert failed_res["decision"] is None
    assert failed_res["justification"] is None
    assert failed_res["error"] and expected_error_fragment in failed_res["error"]

    assert ok_res["interest_id"] == ok_interest["id"]
    assert ok_res["status"] == "evaluated"
    assert ok_res["decision"] == "approved"
    assert ok_res["justification"] == "Contempla infraestrutura em nuvem."
    assert ok_res["error"] is None

    # Apenas o item bem-sucedido foi persistido
    assert len(fake_db.relevance_evaluations) == 1
    assert fake_db.relevance_evaluations[0]["interest_id"] == ok_interest["id"]


def test_stage2_evaluate_handles_mixed_batch_and_retries_only_failed_item(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = fake_db.add_user(
        email="misto-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    reused_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Interesse Reaproveitado",
        description="Já avaliado.",
        triage_terms=["reuso"],
        status="active",
    )
    paused_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Interesse Pausado",
        description="Deve ser pulado.",
        triage_terms=["pausa"],
        status="paused",
    )
    eval_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Interesse Avaliado Agora",
        description="Editais de computação em nuvem.",
        triage_terms=["nuvem"],
        status="active",
    )
    retry_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Interesse com Falha Temporária",
        description="Editais de robótica.",
        triage_terms=["robótica"],
        status="active",
    )

    edital_url = "https://oportunidades.sigepe.gov.br/edital/lote-misto"
    fake_db.add_relevance_evaluation(
        edital_url=edital_url,
        interest_id=reused_interest["id"],
        interest_updated_at=reused_interest["updated_at"],
        stage_1_passed=True,
        decision="approved",
        justification="Decisão previamente salva.",
    )

    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")

    def fake_create_first(**kwargs):
        user_content = kwargs["messages"][1]["content"]
        if "Interesse Avaliado Agora" in user_content:
            return MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps(
                                {
                                    "decision": "approved",
                                    "justification": "Compatível com computação em nuvem.",
                                }
                            )
                        )
                    )
                ]
            )
        raise openai.APITimeoutError(request=req)

    payload = {
        "edital_url": edital_url,
        "items": [
            _valid_stage2_item(
                interest_id=reused_interest["id"],
                interest_updated_at=reused_interest["updated_at"].isoformat(),
            ),
            _valid_stage2_item(
                interest_id=paused_interest["id"],
                interest_updated_at=paused_interest["updated_at"].isoformat(),
            ),
            _valid_stage2_item(
                interest_id=eval_interest["id"],
                interest_updated_at=eval_interest["updated_at"].isoformat(),
            ),
            _valid_stage2_item(
                interest_id=retry_interest["id"],
                interest_updated_at=retry_interest["updated_at"].isoformat(),
            ),
        ],
    }

    first_client = MagicMock()
    first_client.chat.completions.create.side_effect = fake_create_first

    with patch("api.app.llm_client.openai.OpenAI", return_value=first_client):
        first_resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json=payload,
        )

    assert first_resp.status_code == 200
    assert first_client.chat.completions.create.call_count == 2
    first_results = first_resp.json()["results"]
    assert [r["status"] for r in first_results] == [
        "reused",
        "skipped_stale",
        "evaluated",
        "failed",
    ]
    assert first_results[0]["decision"] == "approved"
    assert first_results[2]["decision"] == "approved"
    assert first_results[3]["decision"] is None
    assert first_results[3]["justification"] is None
    assert first_results[3]["error"]

    # Confirma via GET /api/internal/interests/active que apenas o item avaliado foi persistido
    active_resp = client.get("/api/internal/interests/active", headers=INTERNAL_HEADERS)
    assert active_resp.status_code == 200
    evals_by_interest = {
        entry["id"]: entry["evaluations"] for entry in active_resp.json()["interests"]
    }
    assert len(evals_by_interest[eval_interest["id"]]) == 1
    assert evals_by_interest[retry_interest["id"]] == []

    # Segunda chamada com o mesmo lote: retenta APENAS o item que falhou
    second_client = MagicMock()
    second_client.chat.completions.create.return_value = MagicMock(
        choices=[
            MagicMock(
                message=MagicMock(
                    content=json.dumps(
                        {
                            "decision": "rejected",
                            "justification": "Não menciona robótica no objeto do edital.",
                        }
                    )
                )
            )
        ]
    )

    with patch("api.app.llm_client.openai.OpenAI", return_value=second_client):
        second_resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json=payload,
        )

    assert second_resp.status_code == 200
    assert second_client.chat.completions.create.call_count == 1
    second_results = second_resp.json()["results"]
    assert [r["status"] for r in second_results] == [
        "reused",
        "skipped_stale",
        "reused",
        "evaluated",
    ]
    assert second_results[3]["decision"] == "rejected"
    assert second_results[3]["justification"] == "Não menciona robótica no objeto do edital."
    assert second_results[3]["error"] is None


def test_stage2_evaluate_missing_openrouter_key_fails_only_eligible_items_without_client(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")

    user = fake_db.add_user(
        email="sem-chave-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    reused_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Reaproveitado",
        description="Já salvo.",
        triage_terms=["dados"],
        status="active",
    )
    paused_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Pausado",
        description="Ignorado.",
        triage_terms=["pausa"],
        status="paused",
    )
    eligible_interest = fake_db.add_interest(
        user_id=user["id"],
        title="Elegível Sem Chave",
        description="Precisaria de IA.",
        triage_terms=["ia"],
        status="active",
    )

    edital_url = "https://oportunidades.sigepe.gov.br/edital/sem-chave"
    fake_db.add_relevance_evaluation(
        edital_url=edital_url,
        interest_id=reused_interest["id"],
        interest_updated_at=reused_interest["updated_at"],
        stage_1_passed=True,
        decision="approved",
        justification="Avaliação já existente.",
    )

    with patch("api.app.llm_client.openai.OpenAI") as openai_cls:
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={
                "edital_url": edital_url,
                "items": [
                    _valid_stage2_item(
                        interest_id=reused_interest["id"],
                        interest_updated_at=reused_interest["updated_at"].isoformat(),
                    ),
                    _valid_stage2_item(
                        interest_id=paused_interest["id"],
                        interest_updated_at=paused_interest["updated_at"].isoformat(),
                    ),
                    _valid_stage2_item(
                        interest_id=eligible_interest["id"],
                        interest_updated_at=eligible_interest["updated_at"].isoformat(),
                    ),
                ],
            },
        )

    assert resp.status_code == 200
    openai_cls.assert_not_called()
    assert len(fake_db.relevance_evaluations) == 1

    results = resp.json()["results"]
    assert [r["status"] for r in results] == ["reused", "skipped_stale", "failed"]
    assert results[0]["decision"] == "approved"
    assert results[2]["decision"] is None
    assert results[2]["justification"] is None
    assert "OPENROUTER_API_KEY" in (results[2]["error"] or "")


def test_stage2_evaluate_enforces_serverless_call_timeout_and_batch_deadline(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    from api.app import relevance_evaluation_service

    monkeypatch.setattr(relevance_evaluation_service, "STAGE2_BATCH_TIMEOUT_SECONDS", 0.05)

    user = fake_db.add_user(
        email="deadline-stage2@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    interests = [
        fake_db.add_interest(
            user_id=user["id"],
            title=f"Interesse {idx}",
            description=f"Descrição {idx}.",
            triage_terms=["ia"],
            status="active",
        )
        for idx in range(1, 7)
    ]

    barrier = threading.Barrier(5, timeout=2.0)
    recorded_timeouts: list[float] = []
    timeouts_lock = threading.Lock()

    def fake_create(**kwargs):
        with timeouts_lock:
            recorded_timeouts.append(kwargs["timeout"])
        barrier.wait()
        time.sleep(0.06)
        return MagicMock(
            choices=[
                MagicMock(
                    message=MagicMock(
                        content=json.dumps(
                            {
                                "decision": "approved",
                                "justification": "Avaliado na primeira onda.",
                            }
                        )
                    )
                )
            ]
        )

    fake_client = MagicMock()
    fake_client.chat.completions.create.side_effect = fake_create

    edital_url = "https://oportunidades.sigepe.gov.br/edital/deadline"
    items = [
        _valid_stage2_item(
            interest_id=interest["id"],
            interest_updated_at=interest["updated_at"].isoformat(),
        )
        for interest in interests
    ]

    with patch("api.app.llm_client.openai.OpenAI", return_value=fake_client):
        resp = client.post(
            "/api/internal/relevance-evaluations/evaluate",
            headers=INTERNAL_HEADERS,
            json={"edital_url": edital_url, "items": items},
        )

    assert resp.status_code == 200
    assert fake_client.chat.completions.create.call_count == 5
    assert all(0 < t <= relevance_evaluation_service.STAGE2_LLM_TIMEOUT_SECONDS for t in recorded_timeouts)

    results = resp.json()["results"]
    evaluated = [r for r in results if r["status"] == "evaluated"]
    failed = [r for r in results if r["status"] == "failed"]
    assert len(evaluated) == 5
    assert len(failed) == 1
    assert "Timeout" in (failed[0]["error"] or "")
    assert len(fake_db.relevance_evaluations) == 5
