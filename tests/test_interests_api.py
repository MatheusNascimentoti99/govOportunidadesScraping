"""
Testes HTTP do painel de Interesses do Usuário – tests/test_interests_api.py
============================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db`
sobrescrito por `FakeUsersDB`: CRUD completo, pausa/reativação, atualização de
`updated_at` e isolamento estrito entre Usuários.
"""
from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.conftest import FakeUsersDB, login_as


# ─────────────────────────────────────────────────────────────────────────────
# Slice 1: Autenticação, listagem vazia e criação de Interesses
# ─────────────────────────────────────────────────────────────────────────────

def test_list_and_create_interests_require_active_session(client: TestClient):
    assert client.get("/api/interests").status_code == 401
    assert (
        client.post(
            "/api/interests",
            json={
                "title": "Ciência de Dados",
                "description": "Editais de pesquisa em ciência de dados e IA aplicada.",
            },
        ).status_code
        == 401
    )


def test_user_creates_interest_with_and_without_triage_terms_and_lists_them(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    empty_resp = client.get("/api/interests")
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"interests": [], "total": 0}

    with_terms_resp = client.post(
        "/api/interests",
        json={
            "title": "  Inteligência Artificial no Setor Público  ",
            "description": "  Editais para projetos de IA aplicada à gestão pública.  ",
            "triage_terms": ["  inteligência artificial ", "machine learning", "", "  ", "inteligência artificial"],
        },
    )
    assert with_terms_resp.status_code == 201
    created_with_terms = with_terms_resp.json()
    assert created_with_terms["id"] == 1
    assert created_with_terms["title"] == "Inteligência Artificial no Setor Público"
    assert created_with_terms["description"] == "Editais para projetos de IA aplicada à gestão pública."
    assert created_with_terms["triage_terms"] == ["inteligência artificial", "machine learning"]
    assert created_with_terms["status"] == "active"
    assert created_with_terms["created_at"]
    assert created_with_terms["updated_at"]

    without_terms_resp = client.post(
        "/api/interests",
        json={
            "title": "Engenharia Civil",
            "description": "Oportunidades para fiscalização de obras e infraestrutura.",
        },
    )
    assert without_terms_resp.status_code == 201
    created_without_terms = without_terms_resp.json()
    assert created_without_terms["triage_terms"] == []
    assert created_without_terms["status"] == "active"

    list_resp = client.get("/api/interests")
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["total"] == 2
    assert [item["title"] for item in list_data["interests"]] == [
        "Engenharia Civil",
        "Inteligência Artificial no Setor Público",
    ]


def test_create_interest_rejects_blank_title_or_description(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    blank_title = client.post(
        "/api/interests",
        json={"title": "   ", "description": "Descrição válida."},
    )
    assert blank_title.status_code == 422

    blank_desc = client.post(
        "/api/interests",
        json={"title": "Título válido", "description": "   "},
    )
    assert blank_desc.status_code == 422

    null_terms = client.post(
        "/api/interests",
        json={
            "title": "Termos Nulos",
            "description": "Aceita triage_terms explícito como null.",
            "triage_terms": None,
        },
    )
    assert null_terms.status_code == 201
    assert null_terms.json()["triage_terms"] == []

    too_many_terms = client.post(
        "/api/interests",
        json={
            "title": "Muitos Termos",
            "description": "Excede limite de termos.",
            "triage_terms": [f"termo-{i}" for i in range(51)],
        },
    )
    assert too_many_terms.status_code == 422

    too_long_term = client.post(
        "/api/interests",
        json={
            "title": "Termo Longo",
            "description": "Excede limite por termo.",
            "triage_terms": ["x" * 101],
        },
    )
    assert too_long_term.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# Slice 2: Visualização individual e edição de Interesse com updated_at
# ─────────────────────────────────────────────────────────────────────────────

def test_user_can_view_and_edit_own_interest_and_advances_updated_at(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    created = client.post(
        "/api/interests",
        json={
            "title": "Segurança Cibernética",
            "description": "Editais de defesa cibernética e privacidade.",
            "triage_terms": ["cibersegurança", "lgpd"],
        },
    ).json()

    fetched_resp = client.get(f"/api/interests/{created['id']}")
    assert fetched_resp.status_code == 200
    assert fetched_resp.json() == created

    updated_resp = client.put(
        f"/api/interests/{created['id']}",
        json={
            "title": "Segurança Cibernética e Cloud",
            "description": "Editais de defesa cibernética, LGPD e nuvem governamental.",
            "triage_terms": [],
        },
    )
    assert updated_resp.status_code == 200
    updated = updated_resp.json()
    assert updated["id"] == created["id"]
    assert updated["title"] == "Segurança Cibernética e Cloud"
    assert updated["description"] == "Editais de defesa cibernética, LGPD e nuvem governamental."
    assert updated["triage_terms"] == []
    assert updated["status"] == "active"
    assert updated["created_at"] == created["created_at"]
    assert updated["updated_at"] > created["updated_at"]

    # Alteração persiste na listagem subsequente
    listed = client.get("/api/interests").json()["interests"]
    assert len(listed) == 1
    assert listed[0] == updated


def test_view_and_edit_nonexistent_interest_returns_404(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    assert client.get("/api/interests/9999").status_code == 404
    assert (
        client.put(
            "/api/interests/9999",
            json={"title": "Novo", "description": "Nova descrição."},
        ).status_code
        == 404
    )


# ─────────────────────────────────────────────────────────────────────────────
# Slice 3: Pausa e reativação de Interesse sem perda de dados
# ─────────────────────────────────────────────────────────────────────────────

def test_user_can_pause_and_reactivate_interest_preserving_data_and_advancing_updated_at(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    created = client.post(
        "/api/interests",
        json={
            "title": "Gestão Ambiental",
            "description": "Editais relacionados a licenciamento ambiental e saneamento.",
            "triage_terms": ["saneamento", "licenciamento"],
        },
    ).json()

    # Reativar um Interesse já ativo retorna 409
    already_active = client.post(f"/api/interests/{created['id']}/reactivate")
    assert already_active.status_code == 409

    # Pausar preserva título, descrição e termos de triagem e avança updated_at
    paused_resp = client.post(f"/api/interests/{created['id']}/pause")
    assert paused_resp.status_code == 200
    paused = paused_resp.json()
    assert paused["status"] == "paused"
    assert paused["title"] == created["title"]
    assert paused["description"] == created["description"]
    assert paused["triage_terms"] == created["triage_terms"]
    assert paused["updated_at"] > created["updated_at"]

    # Pausar um Interesse já pausado retorna 409
    already_paused = client.post(f"/api/interests/{created['id']}/pause")
    assert already_paused.status_code == 409

    # Reativar restaura status active mantendo todos os dados e avançando updated_at
    reactivated_resp = client.post(f"/api/interests/{created['id']}/reactivate")
    assert reactivated_resp.status_code == 200
    reactivated = reactivated_resp.json()
    assert reactivated["status"] == "active"
    assert reactivated["title"] == created["title"]
    assert reactivated["description"] == created["description"]
    assert reactivated["triage_terms"] == created["triage_terms"]
    assert reactivated["updated_at"] > paused["updated_at"]


def test_pause_and_reactivate_nonexistent_interest_return_404(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    assert client.post("/api/interests/9999/pause").status_code == 404
    assert client.post("/api/interests/9999/reactivate").status_code == 404


# ─────────────────────────────────────────────────────────────────────────────
# Slice 4: Exclusão permanente de Interesse
# ─────────────────────────────────────────────────────────────────────────────

def test_user_can_permanently_delete_own_interest(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    created = client.post(
        "/api/interests",
        json={
            "title": "Direito Administrativo",
            "description": "Editais para assessoria jurídica e licitações.",
        },
    ).json()

    del_resp = client.delete(f"/api/interests/{created['id']}")
    assert del_resp.status_code == 204
    assert del_resp.content == b""

    # Após exclusão, não aparece na listagem e retorna 404 ao consultar ou excluir novamente
    assert client.get("/api/interests").json() == {"interests": [], "total": 0}
    assert client.get(f"/api/interests/{created['id']}").status_code == 404
    assert client.delete(f"/api/interests/{created['id']}").status_code == 404


# ─────────────────────────────────────────────────────────────────────────────
# Slice 5: Isolamento estrito entre Usuários e proteção de sessão em todas as rotas
# ─────────────────────────────────────────────────────────────────────────────

def test_user_cannot_view_edit_pause_reactivate_or_delete_another_users_interest(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    # Usuário A cria um Interesse
    login_as(client, fake_db, email="ana@gov.br")
    ana_interest = client.post(
        "/api/interests",
        json={
            "title": "Saúde Pública",
            "description": "Editais de pesquisa em epidemiologia e SUS.",
            "triage_terms": ["epidemiologia", "sus"],
        },
    ).json()

    # Usuário B faz login e não vê o Interesse de A, nem consegue acessá-lo ou alterá-lo
    client.cookies.clear()
    login_as(client, fake_db, email="bruno@gov.br")

    assert client.get("/api/interests").json() == {"interests": [], "total": 0}
    assert client.get(f"/api/interests/{ana_interest['id']}").status_code == 404
    assert (
        client.put(
            f"/api/interests/{ana_interest['id']}",
            json={"title": "Invasão", "description": "Tentativa de edição indevida."},
        ).status_code
        == 404
    )
    assert client.post(f"/api/interests/{ana_interest['id']}/pause").status_code == 404
    assert client.post(f"/api/interests/{ana_interest['id']}/reactivate").status_code == 404
    assert client.delete(f"/api/interests/{ana_interest['id']}").status_code == 404

    # Mesmo um Admin não consegue acessar ou modificar Interesses de outro Usuário nesta rota
    client.cookies.clear()
    login_as(client, fake_db, email="admin@gov.br", role="admin")
    assert client.get("/api/interests").json() == {"interests": [], "total": 0}
    assert client.get(f"/api/interests/{ana_interest['id']}").status_code == 404
    assert client.delete(f"/api/interests/{ana_interest['id']}").status_code == 404

    # Dados do Usuário A permanecem intactos
    client.cookies.clear()
    login_as(client, fake_db, email="ana@gov.br")
    fetched = client.get(f"/api/interests/{ana_interest['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == ana_interest


def test_all_interest_endpoints_reject_unauthenticated_and_revoked_sessions(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    ana = login_as(client, fake_db, email="ana@gov.br")
    ana_cookie = client.cookies.get("access_token")
    assert ana_cookie is not None

    created = client.post(
        "/api/interests",
        json={"title": "Educação", "description": "Editais de políticas educacionais."},
    ).json()
    interest_id = created["id"]

    # Após logout, todas as rotas de Interesses rejeitam com 401
    assert client.post("/api/auth/logout").status_code == 200

    assert client.get("/api/interests").status_code == 401
    assert (
        client.post(
            "/api/interests",
            json={"title": "Novo", "description": "Sem sessão."},
        ).status_code
        == 401
    )
    assert client.get(f"/api/interests/{interest_id}").status_code == 401
    assert (
        client.put(
            f"/api/interests/{interest_id}",
            json={"title": "Edit", "description": "Sem sessão."},
        ).status_code
        == 401
    )
    assert client.post(f"/api/interests/{interest_id}/pause").status_code == 401
    assert client.post(f"/api/interests/{interest_id}/reactivate").status_code == 401
    assert client.delete(f"/api/interests/{interest_id}").status_code == 401

    # Quando Admin recusa o Usuário, um cookie JWT emitido anteriormente é rejeitado com 401
    login_as(client, fake_db, email="admin@gov.br", role="admin")
    with patch("smtplib.SMTP"):
        reject_resp = client.post(f"/api/admin/users/{ana['id']}/reject")
    assert reject_resp.status_code == 200

    client.cookies.clear()
    client.cookies.set("access_token", ana_cookie)
    assert client.get("/api/interests").status_code == 401
    assert client.get(f"/api/interests/{interest_id}").status_code == 401
    assert client.post(f"/api/interests/{interest_id}/pause").status_code == 401
    assert client.delete(f"/api/interests/{interest_id}").status_code == 401




