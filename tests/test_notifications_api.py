"""
Testes HTTP do histórico de Notificações enviadas – tests/test_notifications_api.py
===================================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db`
sobrescrito por `FakeUsersDB`: autenticação, isolamento entre Usuários,
ordenação, paginação (`limit`/`offset`, `total` completo, página vazia, validação
422), deduplicação por Interesse, preferência histórica pela Avaliação de
Relevância registrada até o envio, fallback para a mais recente e Interesses
excluídos.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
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
    assert response.json() == {
        "notifications": [],
        "total": 0,
        "limit": 20,
        "offset": 0,
    }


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


def _seed_notifications_newest_first(
    fake_db: FakeUsersDB,
    *,
    user_id: int,
    count: int,
    slug: str = "edital",
    start: datetime = BASE,
    step_minutes: int = 1,
) -> list[dict]:
    created = [
        fake_db.add_notification(
            user_id=user_id,
            edital_url=f"https://oportunidades.sigepe.gov.br/oportunidades-portal/api/html/{slug}-{idx}",
            sent_at=start + timedelta(minutes=idx * step_minutes),
        )
        for idx in range(count)
    ]
    return list(reversed(created))


def test_pagination_defaults_limit_20_offset_0_and_navigates_pages(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="paginacao@gov.br")
    expected = _seed_notifications_newest_first(fake_db, user_id=user["id"], count=25)
    expected_ids = [item["id"] for item in expected]

    first_page = client.get("/api/notifications")
    assert first_page.status_code == 200
    first_data = first_page.json()
    assert first_data["total"] == 25
    assert first_data["limit"] == 20
    assert first_data["offset"] == 0
    first_ids = [item["id"] for item in first_data["notifications"]]
    assert first_ids == expected_ids[:20]

    second_page = client.get("/api/notifications?offset=20")
    assert second_page.status_code == 200
    second_data = second_page.json()
    assert second_data["total"] == 25
    assert second_data["limit"] == 20
    assert second_data["offset"] == 20
    second_ids = [item["id"] for item in second_data["notifications"]]
    assert second_ids == expected_ids[20:]
    assert first_ids + second_ids == expected_ids

    custom_page = client.get("/api/notifications?limit=10&offset=10")
    assert custom_page.status_code == 200
    custom_data = custom_page.json()
    assert custom_data["total"] == 25
    assert custom_data["limit"] == 10
    assert custom_data["offset"] == 10
    assert [item["id"] for item in custom_data["notifications"]] == expected_ids[10:20]


def test_pagination_supports_maximum_limit_100(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = login_as(client, fake_db, email="maxlimit@gov.br")
    expected = _seed_notifications_newest_first(fake_db, user_id=user["id"], count=105)
    expected_ids = [item["id"] for item in expected]

    page_one = client.get("/api/notifications?limit=100")
    assert page_one.status_code == 200
    data_one = page_one.json()
    assert data_one["total"] == 105
    assert data_one["limit"] == 100
    assert data_one["offset"] == 0
    assert [item["id"] for item in data_one["notifications"]] == expected_ids[:100]

    page_two = client.get("/api/notifications?limit=100&offset=100")
    assert page_two.status_code == 200
    data_two = page_two.json()
    assert data_two["total"] == 105
    assert data_two["limit"] == 100
    assert data_two["offset"] == 100
    assert [item["id"] for item in data_two["notifications"]] == expected_ids[100:]


@pytest.mark.parametrize("offset", [25, 40])
def test_pagination_empty_last_page_preserves_total_limit_and_offset(
    client: TestClient,
    fake_db: FakeUsersDB,
    offset: int,
):
    user = login_as(client, fake_db, email="ultima-vazia@gov.br")
    _seed_notifications_newest_first(fake_db, user_id=user["id"], count=25)

    response = client.get(f"/api/notifications?limit=20&offset={offset}")

    assert response.status_code == 200
    assert response.json() == {
        "notifications": [],
        "total": 25,
        "limit": 20,
        "offset": offset,
    }


@pytest.mark.parametrize(
    "query_string",
    [
        "limit=0",
        "limit=-1",
        "limit=101",
        "limit=abc",
        "limit=1.5",
        "offset=-1",
        "offset=abc",
        "offset=2.5",
    ],
)
def test_pagination_rejects_invalid_params_with_422(
    client: TestClient,
    fake_db: FakeUsersDB,
    query_string: str,
):
    login_as(client, fake_db, email="validacao@gov.br")

    response = client.get(f"/api/notifications?{query_string}")

    assert response.status_code == 422


def test_pagination_isolates_notifications_between_users(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user_a = login_as(client, fake_db, email="user-a@gov.br")
    user_b = login_as(client, fake_db, email="user-b@gov.br")

    expected_a = _seed_notifications_newest_first(
        fake_db,
        user_id=user_a["id"],
        count=5,
        slug="user-a",
        start=BASE,
        step_minutes=2,
    )
    expected_b = _seed_notifications_newest_first(
        fake_db,
        user_id=user_b["id"],
        count=3,
        slug="user-b",
        start=BASE + timedelta(minutes=1),
        step_minutes=2,
    )
    ids_a = [item["id"] for item in expected_a]
    ids_b = [item["id"] for item in expected_b]

    login_as(client, fake_db, email="user-a@gov.br")
    collected_a: list[int] = []
    for offset in (0, 2, 4):
        resp = client.get(f"/api/notifications?limit=2&offset={offset}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 5
        assert body["limit"] == 2
        assert body["offset"] == offset
        page_ids = [item["id"] for item in body["notifications"]]
        assert page_ids == ids_a[offset : offset + 2]
        collected_a.extend(page_ids)
    assert collected_a == ids_a
    assert set(collected_a).isdisjoint(ids_b)

    login_as(client, fake_db, email="user-b@gov.br")
    collected_b: list[int] = []
    for offset in (0, 2, 4):
        resp = client.get(f"/api/notifications?limit=2&offset={offset}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert body["limit"] == 2
        assert body["offset"] == offset
        page_ids = [item["id"] for item in body["notifications"]]
        assert page_ids == ids_b[offset : offset + 2]
        collected_b.extend(page_ids)
    assert collected_b == ids_b
    assert set(collected_b).isdisjoint(ids_a)
