"""
Testes dos endpoints internos de Avaliação de Relevância – tests/test_relevance_evaluations_api.py
==================================================================================================
Testa schema DDL, autenticação por X-API-Key, filtragem de Interesses ativos de Usuários aprovados,
reaproveitamento por versão (`updated_at`) e persistência idempotente em lote via `TestClient` + `FakeUsersDB`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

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
