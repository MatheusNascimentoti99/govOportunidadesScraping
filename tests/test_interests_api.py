"""
Testes HTTP do painel de Interesses do Usuário – tests/test_interests_api.py
============================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db`
sobrescrito por `FakeUsersDB`: CRUD completo, geração automática de termos de
triagem via OpenRouter (Issue #8), pausa/reativação, atualização de `updated_at`
e isolamento estrito entre Usuários.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi.testclient import TestClient

from tests.conftest import FakeUsersDB, login_as


def _mock_openrouter_response(content: object, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    if status_code >= 400:
        http_err = requests.HTTPError(f"{status_code} Error", response=resp)
        resp.raise_for_status.side_effect = http_err
    else:
        resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "choices": [{"message": {"content": content}}],
    }
    return resp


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


def test_user_creates_interest_with_manual_and_auto_generated_triage_terms_and_lists_them(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
    login_as(client, fake_db, email="pesquisadora@gov.br")

    empty_resp = client.get("/api/interests")
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"interests": [], "total": 0}

    # Criação com termos manuais preserva os termos normalizados e NÃO chama OpenRouter
    with patch("api.app.triage_terms_service.requests.post") as mock_post:
        with_terms_resp = client.post(
            "/api/interests",
            json={
                "title": "  Inteligência Artificial no Setor Público  ",
                "description": "  Editais para projetos de IA aplicada à gestão pública.  ",
                "triage_terms": [
                    "  inteligência artificial ",
                    "machine learning",
                    "",
                    "  ",
                    "inteligência artificial",
                ],
            },
        )
    mock_post.assert_not_called()
    assert with_terms_resp.status_code == 201
    created_with_terms = with_terms_resp.json()
    assert created_with_terms["id"] == 1
    assert created_with_terms["title"] == "Inteligência Artificial no Setor Público"
    assert created_with_terms["description"] == "Editais para projetos de IA aplicada à gestão pública."
    assert created_with_terms["triage_terms"] == ["inteligência artificial", "machine learning"]
    assert created_with_terms["status"] == "active"
    assert created_with_terms["created_at"]
    assert created_with_terms["updated_at"]

    # Criação omitindo triage_terms aciona OpenRouter, normaliza e persiste os termos gerados
    openrouter_reply = _mock_openrouter_response(
        json.dumps(
            [
                "  engenharia civil  ",
                "obras públicas",
                "ENGENHARIA CIVIL",
                "",
                "   ",
                "infraestrutura",
            ]
        )
    )
    with patch("api.app.triage_terms_service.requests.post", return_value=openrouter_reply) as mock_post:
        without_terms_resp = client.post(
            "/api/interests",
            json={
                "title": "Engenharia Civil",
                "description": "Oportunidades para fiscalização de obras e infraestrutura.",
            },
        )

    assert mock_post.call_count == 1
    call_args, call_kwargs = mock_post.call_args
    assert call_args[0] == "https://openrouter.ai/api/v1/chat/completions"
    assert call_kwargs["headers"]["Authorization"] == "Bearer test-openrouter-api-key"
    sent_payload = call_kwargs["json"]
    assert sent_payload["model"] == "openai/gpt-4o-mini"
    user_prompt = sent_payload["messages"][-1]["content"]
    assert "Engenharia Civil" in user_prompt
    assert "Oportunidades para fiscalização de obras e infraestrutura." in user_prompt

    assert without_terms_resp.status_code == 201
    created_without_terms = without_terms_resp.json()
    assert created_without_terms["triage_terms"] == [
        "engenharia civil",
        "obras públicas",
        "infraestrutura",
    ]
    assert created_without_terms["status"] == "active"

    list_resp = client.get("/api/interests")
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["total"] == 2
    assert [item["title"] for item in list_data["interests"]] == [
        "Engenharia Civil",
        "Inteligência Artificial no Setor Público",
    ]
    assert list_data["interests"][0]["triage_terms"] == [
        "engenharia civil",
        "obras públicas",
        "infraestrutura",
    ]


@pytest.mark.parametrize(
    "blank_terms_payload,raw_llm_content,expected_terms",
    [
        (
            None,
            '```json\n["políticas públicas", "avaliação de impacto"]\n```',
            ["políticas públicas", "avaliação de impacto"],
        ),
        (
            [],
            json.dumps({"triage_terms": ["  governança digital ", "dados abertos", "Dados Abertos"]}),
            ["governança digital", "dados abertos"],
        ),
        (
            ["", "   "],
            json.dumps(
                [
                    "pesquisa aplicada",
                    "x" * 101,
                    123,
                    None,
                    "inovação tecnológica",
                ]
            ),
            ["pesquisa aplicada", "inovação tecnológica"],
        ),
    ],
)
def test_create_interest_auto_generates_terms_for_null_empty_or_whitespace_inputs_and_parses_formats(
    client: TestClient,
    fake_db: FakeUsersDB,
    blank_terms_payload,
    raw_llm_content: str,
    expected_terms: list[str],
):
    login_as(client, fake_db, email="pesquisadora@gov.br")
    reply = _mock_openrouter_response(raw_llm_content)

    with patch("api.app.triage_terms_service.requests.post", return_value=reply) as mock_post:
        resp = client.post(
            "/api/interests",
            json={
                "title": "Inovação no Governo",
                "description": "Editais de inovação, dados abertos e políticas públicas.",
                "triage_terms": blank_terms_payload,
            },
        )

    assert mock_post.call_count == 1
    assert resp.status_code == 201
    created = resp.json()
    assert created["triage_terms"] == expected_terms

    listed = client.get("/api/interests").json()["interests"]
    assert listed[0]["triage_terms"] == expected_terms


def test_create_interest_caps_auto_generated_terms_at_50(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")
    reply = _mock_openrouter_response(json.dumps([f"termo-{i}" for i in range(65)]))

    with patch("api.app.triage_terms_service.requests.post", return_value=reply):
        resp = client.post(
            "/api/interests",
            json={
                "title": "Tema Amplo",
                "description": "Editais abrangentes com muitos termos potenciais.",
            },
        )

    assert resp.status_code == 201
    terms = resp.json()["triage_terms"]
    assert len(terms) == 50
    assert terms[0] == "termo-0"
    assert terms[-1] == "termo-49"


def test_create_interest_rejects_blank_title_or_description_and_invalid_manual_terms(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    with patch("api.app.triage_terms_service.requests.post") as mock_post:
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

    mock_post.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 2: Visualização individual e edição de Interesse com updated_at
# ─────────────────────────────────────────────────────────────────────────────

def test_user_can_view_and_edit_own_interest_clearing_or_providing_terms(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    with patch("api.app.triage_terms_service.requests.post") as mock_post:
        created = client.post(
            "/api/interests",
            json={
                "title": "Segurança Cibernética",
                "description": "Editais de defesa cibernética e privacidade.",
                "triage_terms": ["cibersegurança", "lgpd"],
            },
        ).json()
    mock_post.assert_not_called()

    fetched_resp = client.get(f"/api/interests/{created['id']}")
    assert fetched_resp.status_code == 200
    assert fetched_resp.json() == created

    # Edição com termos manuais preserva os termos e NÃO chama OpenRouter
    with patch("api.app.triage_terms_service.requests.post") as mock_post:
        manual_update_resp = client.put(
            f"/api/interests/{created['id']}",
            json={
                "title": "Segurança Cibernética e Privacidade",
                "description": "Editais de defesa cibernética, privacidade e LGPD.",
                "triage_terms": ["privacidade", "lgpd"],
            },
        )
    mock_post.assert_not_called()
    assert manual_update_resp.status_code == 200
    manual_updated = manual_update_resp.json()
    assert manual_updated["triage_terms"] == ["privacidade", "lgpd"]
    assert manual_updated["updated_at"] > created["updated_at"]

    # Edição limpando triage_terms ([]) aciona OpenRouter, salva novos termos e avança updated_at
    regen_reply = _mock_openrouter_response(
        json.dumps(["defesa cibernética", "cloud governamental", "lgpd"])
    )
    with patch("api.app.triage_terms_service.requests.post", return_value=regen_reply) as mock_post:
        updated_resp = client.put(
            f"/api/interests/{created['id']}",
            json={
                "title": "Segurança Cibernética e Cloud",
                "description": "Editais de defesa cibernética, LGPD e nuvem governamental.",
                "triage_terms": [],
            },
        )

    assert mock_post.call_count == 1
    user_prompt = mock_post.call_args.kwargs["json"]["messages"][-1]["content"]
    assert "Segurança Cibernética e Cloud" in user_prompt
    assert "nuvem governamental" in user_prompt

    assert updated_resp.status_code == 200
    updated = updated_resp.json()
    assert updated["id"] == created["id"]
    assert updated["title"] == "Segurança Cibernética e Cloud"
    assert updated["description"] == "Editais de defesa cibernética, LGPD e nuvem governamental."
    assert updated["triage_terms"] == ["defesa cibernética", "cloud governamental", "lgpd"]
    assert updated["status"] == "active"
    assert updated["created_at"] == created["created_at"]
    assert updated["updated_at"] > manual_updated["updated_at"]

    # Alteração persiste na listagem subsequente
    listed = client.get("/api/interests").json()["interests"]
    assert len(listed) == 1
    assert listed[0] == updated


def test_view_and_edit_nonexistent_interest_returns_404_without_invoking_openrouter(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    assert client.get("/api/interests/9999").status_code == 404
    with patch("api.app.triage_terms_service.requests.post") as mock_post:
        resp = client.put(
            "/api/interests/9999",
            json={"title": "Novo", "description": "Nova descrição.", "triage_terms": []},
        )
    assert resp.status_code == 404
    mock_post.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 3: Falhas seguras na geração automática de termos via OpenRouter
# ─────────────────────────────────────────────────────────────────────────────

def test_missing_openrouter_api_key_returns_503_without_creating_or_modifying_interest(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    # Cria um Interesse válido com termos manuais antes de remover a API key
    existing = client.post(
        "/api/interests",
        json={
            "title": "Original",
            "description": "Descrição original.",
            "triage_terms": ["termo original"],
        },
    ).json()

    monkeypatch.setenv("OPENROUTER_API_KEY", "")

    with patch("api.app.triage_terms_service.requests.post") as mock_post:
        create_resp = client.post(
            "/api/interests",
            json={"title": "Sem Chave", "description": "Não deve ser criado."},
        )
        update_resp = client.put(
            f"/api/interests/{existing['id']}",
            json={"title": "Alterado", "description": "Não deve alterar.", "triage_terms": []},
        )

    mock_post.assert_not_called()
    assert create_resp.status_code == 503
    assert "indisponível" in create_resp.json()["detail"].lower()

    assert update_resp.status_code == 503
    assert "indisponível" in update_resp.json()["detail"].lower()

    # Banco permanece intacto: nenhum Interesse quebrado foi inserido e o existente não foi alterado
    listed = client.get("/api/interests").json()["interests"]
    assert listed == [existing]


@pytest.mark.parametrize(
    "post_kwargs",
    [
        {"side_effect": requests.ConnectionError("connection reset")},
        {"side_effect": requests.Timeout("request timed out")},
        {"return_value": _mock_openrouter_response("", status_code=500)},
        {"return_value": _mock_openrouter_response("", status_code=429)},
        {"return_value": _mock_openrouter_response("desculpe, não consegui gerar em JSON")},
        {"return_value": _mock_openrouter_response(json.dumps([]))},
        {"return_value": _mock_openrouter_response(json.dumps(["   ", "x" * 101]))},
    ],
)
def test_openrouter_failures_return_502_and_leave_database_untouched(
    client: TestClient,
    fake_db: FakeUsersDB,
    post_kwargs: dict,
):
    login_as(client, fake_db, email="pesquisadora@gov.br")

    existing = client.post(
        "/api/interests",
        json={
            "title": "Interesse Intacto",
            "description": "Descrição original do Interesse.",
            "triage_terms": ["termo inicial"],
        },
    ).json()

    with patch("api.app.triage_terms_service.requests.post", **post_kwargs):
        create_resp = client.post(
            "/api/interests",
            json={"title": "Novo com Falha", "description": "Não deve persistir."},
        )
        update_resp = client.put(
            f"/api/interests/{existing['id']}",
            json={
                "title": "Título que Não Deve Salvar",
                "description": "Descrição que Não Deve Salvar",
                "triage_terms": [],
            },
        )

    assert create_resp.status_code == 502
    assert create_resp.json()["detail"]

    assert update_resp.status_code == 502
    assert update_resp.json()["detail"]

    listed = client.get("/api/interests").json()["interests"]
    assert listed == [existing]


def test_openapi_documents_502_and_503_on_interest_create_and_update(client: TestClient):
    schema = client.get("/openapi.json").json()
    create_responses = schema["paths"]["/api/interests"]["post"]["responses"]
    update_responses = schema["paths"]["/api/interests/{interest_id}"]["put"]["responses"]

    assert "502" in create_responses
    assert "503" in create_responses
    assert "502" in update_responses
    assert "503" in update_responses


# ─────────────────────────────────────────────────────────────────────────────
# Slice 4: Pausa e reativação de Interesse sem perda de dados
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
# Slice 5: Exclusão permanente de Interesse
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
            "triage_terms": ["licitações", "direito administrativo"],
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
# Slice 6: Isolamento estrito entre Usuários e proteção de sessão em todas as rotas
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
    with patch("api.app.triage_terms_service.requests.post") as mock_post:
        put_resp = client.put(
            f"/api/interests/{ana_interest['id']}",
            json={
                "title": "Invasão",
                "description": "Tentativa de edição indevida.",
                "triage_terms": [],
            },
        )
    assert put_resp.status_code == 404
    mock_post.assert_not_called()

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
        json={
            "title": "Educação",
            "description": "Editais de políticas educacionais.",
            "triage_terms": ["educação"],
        },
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
