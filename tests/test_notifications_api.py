"""
Testes HTTP do histórico de Notificações enviadas – tests/test_notifications_api.py
===================================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db`
sobrescrito por `FakeUsersDB`: autenticação, isolamento entre Usuários,
ordenação, deduplicação por Interesse, preferência histórica pela Avaliação de
Relevância registrada até o envio, fallback para a mais recente e Interesses
excluídos.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from tests.conftest import FakeUsersDB, login_as

BASE = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
EDITAL_A = "https://oportunidades.sigepe.gov.br/oportunidades-portal/api/html/7415"
EDITAL_B = "https://oportunidades.sigepe.gov.br/oportunidades-portal/api/html/9001"


def _interest(
    fake_db: FakeUsersDB,
    *,
    user_id: int,
    title: str,
    status: str = "active",
):
    return fake_db.add_interest(
        user_id=user_id,
        title=title,
        description=f"Editais relacionados a {title}.",
        status=status,
    )


def _evaluation(
    fake_db: FakeUsersDB,
    *,
    interest: dict,
    edital_url: str,
    decision: str = "approved",
    justification: str,
    evaluated_at: datetime,
):
    return fake_db.add_relevance_evaluation(
        edital_url=edital_url,
        interest_id=interest["id"],
        interest_updated_at=interest["updated_at"],
        stage_1_passed=True,
        decision=decision,
        justification=justification,
        evaluated_at=evaluated_at,
    )


def test_sent_notifications_require_authenticated_session(client: TestClient):
    response = client.get("/api/notifications")

    assert response.status_code == 401
    assert response.json()["detail"] == "Autenticação necessária."


def test_empty_history_returns_zero_total(client: TestClient, fake_db: FakeUsersDB):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    response = client.get("/api/notifications")

    assert response.status_code == 200
    assert response.json() == {"notifications": [], "total": 0}


def test_user_sees_only_own_notifications_newest_first(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user_a = login_as(client, fake_db, email="a@gov.br")
    interest_a = _interest(fake_db, user_id=user_a["id"], title="IA no setor público")
    _evaluation(
        fake_db,
        interest=interest_a,
        edital_url=EDITAL_A,
        justification="Casou com IA.",
        evaluated_at=BASE - timedelta(hours=1),
    )
    _evaluation(
        fake_db,
        interest=interest_a,
        edital_url=EDITAL_B,
        justification="Casou com IA.",
        evaluated_at=BASE + timedelta(hours=1),
    )
    older = fake_db.add_notification(
        user_id=user_a["id"],
        edital_url=EDITAL_A,
        sent_at=BASE,
    )
    newer = fake_db.add_notification(
        user_id=user_a["id"],
        edital_url=EDITAL_B,
        sent_at=BASE + timedelta(hours=2),
    )

    user_b = login_as(client, fake_db, email="b@gov.br")
    interest_b = _interest(fake_db, user_id=user_b["id"], title="Saneamento")
    _evaluation(
        fake_db,
        interest=interest_b,
        edital_url=EDITAL_A,
        justification="Casou com saneamento.",
        evaluated_at=BASE,
    )
    fake_db.add_notification(user_id=user_b["id"], edital_url=EDITAL_A, sent_at=BASE)

    login_as(client, fake_db, email="a@gov.br")
    response = client.get("/api/notifications")

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert [item["id"] for item in data["notifications"]] == [newer["id"], older["id"]]
    assert [item["edital_url"] for item in data["notifications"]] == [EDITAL_B, EDITAL_A]
    assert data["notifications"][0]["matched_interests"] == [
        {
            "interest_id": interest_a["id"],
            "title": "IA no setor público",
            "status": "active",
            "justification": "Casou com IA.",
        }
    ]

    login_as(client, fake_db, email="b@gov.br")
    other_response = client.get("/api/notifications")
    assert other_response.status_code == 200
    other_data = other_response.json()
    assert other_data["total"] == 1
    assert other_data["notifications"][0]["id"] != newer["id"]
    assert other_data["notifications"][0]["matched_interests"][0]["interest_id"] == interest_b["id"]


def test_matches_are_deduplicated_and_include_paused_interests(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="pesquisadora@gov.br")
    active_interest = _interest(fake_db, user_id=user["id"], title="Inteligência Artificial")
    paused_interest = _interest(
        fake_db,
        user_id=user["id"],
        title="Infraestrutura",
        status="paused",
    )
    _evaluation(
        fake_db,
        interest=active_interest,
        edital_url=EDITAL_A,
        justification="Avaliação antiga.",
        evaluated_at=BASE - timedelta(hours=2),
    )
    _evaluation(
        fake_db,
        interest=active_interest,
        edital_url=EDITAL_A,
        justification="Avaliação posterior ao envio.",
        evaluated_at=BASE + timedelta(hours=2),
    )
    _evaluation(
        fake_db,
        interest=paused_interest,
        edital_url=EDITAL_A,
        justification="Infraestrutura pausada também casou.",
        evaluated_at=BASE - timedelta(minutes=30),
    )
    fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_A, sent_at=BASE)

    response = client.get("/api/notifications")

    assert response.status_code == 200
    matches = response.json()["notifications"][0]["matched_interests"]
    assert [match["title"] for match in matches] == ["Infraestrutura", "Inteligência Artificial"]
    active_match = next(match for match in matches if match["interest_id"] == active_interest["id"])
    assert active_match["justification"] == "Avaliação antiga."
    paused_match = next(match for match in matches if match["interest_id"] == paused_interest["id"])
    assert paused_match["status"] == "paused"


def test_falls_back_to_latest_approved_evaluation_after_sent_at(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="pesquisadora@gov.br")
    interest = _interest(fake_db, user_id=user["id"], title="Dados públicos")
    _evaluation(
        fake_db,
        interest=interest,
        edital_url=EDITAL_A,
        justification="Avaliação criada depois do envio.",
        evaluated_at=BASE + timedelta(hours=1),
    )
    fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_A, sent_at=BASE)

    response = client.get("/api/notifications")

    matches = response.json()["notifications"][0]["matched_interests"]
    assert len(matches) == 1
    assert matches[0]["justification"] == "Avaliação criada depois do envio."


def test_only_approved_evaluations_are_considered(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="pesquisadora@gov.br")
    interest = _interest(fake_db, user_id=user["id"], title="Segurança cibernética")
    _evaluation(
        fake_db,
        interest=interest,
        edital_url=EDITAL_A,
        justification="Aprovado antes do envio.",
        evaluated_at=BASE - timedelta(hours=1),
    )
    _evaluation(
        fake_db,
        interest=interest,
        edital_url=EDITAL_A,
        decision="rejected",
        justification="Rejeitado depois.",
        evaluated_at=BASE + timedelta(hours=1),
    )
    fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_A, sent_at=BASE)

    response = client.get("/api/notifications")

    matches = response.json()["notifications"][0]["matched_interests"]
    assert len(matches) == 1
    assert matches[0]["justification"] == "Aprovado antes do envio."


def test_edited_interest_keeps_current_title_and_status(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="pesquisadora@gov.br")
    interest = _interest(fake_db, user_id=user["id"], title="Título original")
    _evaluation(
        fake_db,
        interest=interest,
        edital_url=EDITAL_A,
        justification="Casou com o título original.",
        evaluated_at=BASE - timedelta(hours=1),
    )
    fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_A, sent_at=BASE)

    interest["title"] = "Título editado"
    interest["status"] = "paused"
    interest["updated_at"] = BASE + timedelta(hours=1)

    response = client.get("/api/notifications")

    matches = response.json()["notifications"][0]["matched_interests"]
    assert matches == [
        {
            "interest_id": interest["id"],
            "title": "Título editado",
            "status": "paused",
            "justification": "Casou com o título original.",
        }
    ]


def test_deleted_interest_keeps_notification_with_empty_matches(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="pesquisadora@gov.br")
    interest = _interest(fake_db, user_id=user["id"], title="Interesse removido")
    _evaluation(
        fake_db,
        interest=interest,
        edital_url=EDITAL_A,
        justification="Será removido em cascata.",
        evaluated_at=BASE - timedelta(hours=1),
    )
    fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_A, sent_at=BASE)

    delete_response = client.delete(f"/api/interests/{interest['id']}")
    assert delete_response.status_code == 204

    response = client.get("/api/notifications")

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["notifications"][0]["edital_url"] == EDITAL_A
    assert data["notifications"][0]["matched_interests"] == []


def test_other_users_interests_never_leak_into_matches(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user_a = login_as(client, fake_db, email="a@gov.br")
    user_b = login_as(client, fake_db, email="b@gov.br")
    interest_b = _interest(fake_db, user_id=user_b["id"], title="Interesse de outro Usuário")
    _evaluation(
        fake_db,
        interest=interest_b,
        edital_url=EDITAL_A,
        justification="Não deve aparecer para o Usuário A.",
        evaluated_at=BASE - timedelta(hours=1),
    )
    fake_db.add_notification(user_id=user_a["id"], edital_url=EDITAL_A, sent_at=BASE)

    login_as(client, fake_db, email="a@gov.br")
    response = client.get("/api/notifications")

    matches = response.json()["notifications"][0]["matched_interests"]
    assert matches == []


def test_notifications_with_same_sent_at_are_ordered_by_id_desc(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="pesquisadora@gov.br")
    first = fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_A, sent_at=BASE)
    second = fake_db.add_notification(user_id=user["id"], edital_url=EDITAL_B, sent_at=BASE)

    response = client.get("/api/notifications")

    ids = [item["id"] for item in response.json()["notifications"]]
    assert ids == [second["id"], first["id"]]
