"""
Testes HTTP da API FastAPI (Health, remoção de rotas legadas e Notificações consolidadas) – tests/test_api.py
=============================================================================================================
Testa pela fronteira HTTP (`TestClient` + `FakeUsersDB`) com mocks apenas nas fronteiras
externas (`smtplib.SMTP` e OpenAI client para OpenRouter).
"""
from __future__ import annotations

import smtplib
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app.auth import hash_password
from tests.conftest import FakeUsersDB, decode_sent_email

INTERNAL_API_KEY = "test-secret-key"
INTERNAL_HEADERS = {"X-API-Key": INTERNAL_API_KEY}


def _openrouter_client(content: str) -> MagicMock:
    """Mock do cliente OpenAI compatível usado pelos serviços de IA da API."""
    client = MagicMock()
    client.chat.completions.create.return_value = MagicMock(
        choices=[MagicMock(message=MagicMock(content=content))]
    )
    return client


@pytest.fixture(autouse=True)
def configure_internal_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_SECRET_KEY", INTERNAL_API_KEY)


def _notification_payload(
    *,
    user_id: int,
    edital_url: str = "https://oportunidades.sigepe.gov.br/edital/123",
    approved_interests: list[dict] | None = None,
    summary: str = "",
    text: str = "Texto completo do Edital de oportunidade governamental.",
) -> dict:
    return {
        "user_id": user_id,
        "edital_url": edital_url,
        "approved_interests": approved_interests
        if approved_interests is not None
        else [
            {
                "interest_id": 10,
                "title": "Ciência de Dados",
                "justification": "O Edital prevê atuação com análise de dados e IA.",
            }
        ],
        "summary": summary,
        "text": text,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Health check & remoção definitiva das rotas legadas
# ─────────────────────────────────────────────────────────────────────────────

def test_health(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_legacy_public_and_internal_endpoints_removed(client: TestClient):
    assert (
        client.post(
            "/api/subscribe",
            json={"email": "user@example.com", "keywords": "engenharia,civil"},
        ).status_code
        == 404
    )
    assert client.get("/api/unsubscribe").status_code == 404
    assert (
        client.get("/api/internal/subscribers", headers=INTERNAL_HEADERS).status_code == 404
    )
    assert (
        client.post(
            "/api/internal/notifications/check-dedup",
            headers=INTERNAL_HEADERS,
            json={"edital_url": "https://example.com/1", "subscriber_email": "a@b.com"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/internal/notifications/log",
            headers=INTERNAL_HEADERS,
            json={"edital_url": "https://example.com/1", "subscriber_email": "a@b.com"},
        ).status_code
        == 404
    )


# ─────────────────────────────────────────────────────────────────────────────
# Autenticação X-API-Key e validação de payload em POST /api/internal/notifications/send
# ─────────────────────────────────────────────────────────────────────────────

def test_send_notification_requires_valid_api_key(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    payload = _notification_payload(user_id=1)

    assert client.post("/api/internal/notifications/send", json=payload).status_code == 422
    assert (
        client.post(
            "/api/internal/notifications/send",
            headers={"X-API-Key": "wrong-key"},
            json=payload,
        ).status_code
        == 403
    )

    monkeypatch.setenv("API_SECRET_KEY", "")
    assert (
        client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=payload,
        ).status_code
        == 503
    )


def test_send_notification_validates_required_fields(client: TestClient):
    assert (
        client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(user_id=1, approved_interests=[]),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(user_id=1, edital_url="   "),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(user_id=0),
        ).status_code
        == 422
    )


# ─────────────────────────────────────────────────────────────────────────────
# Validação de Usuário ativo (status == 'approved')
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("user_status", ["pending", "rejected", "missing"])
def test_send_notification_ignores_non_approved_or_missing_user(
    client: TestClient,
    fake_db: FakeUsersDB,
    user_status: str,
):
    if user_status == "missing":
        user_id = 999
    else:
        user = fake_db.add_user(
            email=f"{user_status}@gov.br",
            password_hash=hash_password("senha-segura-123"),
            role="user",
            status=user_status,
        )
        user_id = user["id"]

    with patch("smtplib.SMTP") as smtp_mock, patch(
        "api.app.edital_summary_service.get_openrouter_client"
    ) as openrouter_mock:
        resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(user_id=user_id),
        )

    assert resp.status_code == 202
    assert resp.json()["status"] == "ignored"
    assert fake_db.notifications == []
    smtp_mock.assert_not_called()
    openrouter_mock.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# Envio consolidado, conteúdo do e-mail (OpenRouter/SMTP) e deduplicação
# ─────────────────────────────────────────────────────────────────────────────

def test_send_notification_sends_single_consolidated_email_with_openrouter_summary_and_deduplicates(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = fake_db.add_user(
        email="pesquisadora@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    other_user = fake_db.add_user(
        email="outro@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    edital_url = "https://oportunidades.sigepe.gov.br/edital/900"
    payload = _notification_payload(
        user_id=user["id"],
        edital_url=edital_url,
        approved_interests=[
            {
                "interest_id": 10,
                "title": "Ciência de Dados no Setor Público",
                "justification": "Prevê contratação de cientistas de dados para o ministério.",
            },
            {
                "interest_id": 11,
                "title": "Governança de IA",
                "justification": "Inclui implantação de modelos de IA e governança algorítmica.",
            },
            {
                "interest_id": 10,
                "title": "Ciência de Dados no Setor Público",
                "justification": "Duplicata que não deve se repetir no e-mail.",
            },
        ],
        summary="",
        text="Edital para seleção de especialistas em ciência de dados e inteligência artificial.",
    )

    with (
        patch("smtplib.SMTP") as smtp_mock,
        patch(
            "api.app.edital_summary_service.get_openrouter_client",
            return_value=_openrouter_client(
                "Resumo executivo: seleção para projetos de dados e IA até 30/06."
            ),
        ) as openrouter_mock,
    ):
        resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=payload,
        )

    assert resp.status_code == 202
    assert resp.json()["status"] == "queued"
    assert len(fake_db.notifications) == 1
    assert fake_db.notifications[0]["user_id"] == user["id"]
    assert fake_db.notifications[0]["edital_url"] == edital_url

    openrouter_mock.assert_called_once()
    _, recipients, subject, body = decode_sent_email(smtp_mock)
    assert recipients == ["pesquisadora@gov.br"]
    assert "Ciência de Dados no Setor Público" in subject
    assert edital_url in body
    assert "Resumo executivo: seleção para projetos de dados e IA até 30/06." in body
    assert body.count("Ciência de Dados no Setor Público") == 1
    assert "Prevê contratação de cientistas de dados para o ministério." in body
    assert "Governança de IA" in body
    assert "Inclui implantação de modelos de IA e governança algorítmica." in body
    assert "https://painel.govoportunidades.test" in body
    assert "/api/unsubscribe" not in body

    # Reenvio para o mesmo (user_id, edital_url) é deduplicado sem disparar SMTP/OpenRouter
    with patch("smtplib.SMTP") as smtp_dup_mock, patch(
        "api.app.edital_summary_service.get_openrouter_client"
    ) as openrouter_dup_mock:
        dup_resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=payload,
        )

    assert dup_resp.status_code == 202
    assert dup_resp.json()["status"] == "already_sent"
    assert len(fake_db.notifications) == 1
    smtp_dup_mock.assert_not_called()
    openrouter_dup_mock.assert_not_called()

    # Mesmo Edital para outro Usuário aprovado deve ser enviado normalmente
    with (
        patch("smtplib.SMTP") as smtp_other_mock,
        patch(
            "api.app.edital_summary_service.get_openrouter_client",
            return_value=_openrouter_client("Resumo para outro usuário."),
        ),
    ):
        other_resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(
                user_id=other_user["id"],
                edital_url=edital_url,
                approved_interests=[
                    {
                        "interest_id": 22,
                        "title": "Gestão Pública",
                        "justification": "Alinhado ao programa de modernização ministerial.",
                    }
                ],
            ),
        )

    assert other_resp.status_code == 202
    assert other_resp.json()["status"] == "queued"
    assert len(fake_db.notifications) == 2
    _, other_recipients, _, other_body = decode_sent_email(smtp_other_mock)
    assert other_recipients == ["outro@gov.br"]
    assert "Gestão Pública" in other_body

    # Mesmo Usuário para outro Edital também deve ser enviado normalmente
    with patch("smtplib.SMTP") as smtp_new_edital_mock, patch(
        "api.app.edital_summary_service.get_openrouter_client"
    ) as or_unused_mock:
        new_edital_resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(
                user_id=user["id"],
                edital_url="https://oportunidades.sigepe.gov.br/edital/901",
                summary="Resumo pré-gerado do edital 901.",
            ),
        )

    assert new_edital_resp.status_code == 202
    assert new_edital_resp.json()["status"] == "queued"
    assert len(fake_db.notifications) == 3
    or_unused_mock.assert_not_called()
    _, _, _, new_edital_body = decode_sent_email(smtp_new_edital_mock)
    assert "Resumo pré-gerado do edital 901." in new_edital_body


def test_send_notification_falls_back_to_text_excerpt_when_openrouter_fails_or_unconfigured(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    user = fake_db.add_user(
        email="fallback@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )

    with (
        patch("smtplib.SMTP") as smtp_mock,
        patch(
            "api.app.edital_summary_service.get_openrouter_client"
        ) as openrouter_mock,
    ):
        openrouter_mock.return_value.chat.completions.create.side_effect = Exception(
            "OpenRouter timeout"
        )
        resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(
                user_id=user["id"],
                edital_url="https://oportunidades.sigepe.gov.br/edital/fallback-1",
                summary="",
                text="Conteúdo inicial do Edital quando o resumo de IA falhar.",
            ),
        )

    assert resp.status_code == 202
    assert resp.json()["status"] == "queued"
    _, recipients, _, body = decode_sent_email(smtp_mock)
    assert recipients == ["fallback@gov.br"]
    assert "Conteúdo inicial do Edital quando o resumo de IA falhar." in body
    assert "https://oportunidades.sigepe.gov.br/edital/fallback-1" in body
    assert "https://painel.govoportunidades.test" in body

    # Sem OPENROUTER_API_KEY configurada: não tenta chamar OpenRouter e ainda envia com fallback
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    with patch("smtplib.SMTP") as smtp_no_key_mock, patch(
        "api.app.edital_summary_service.get_openrouter_client"
    ) as or_mock:
        resp_no_key = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=_notification_payload(
                user_id=user["id"],
                edital_url="https://oportunidades.sigepe.gov.br/edital/fallback-2",
                summary="",
                text="Texto de fallback sem chave OpenRouter.",
            ),
        )

    assert resp_no_key.status_code == 202
    assert resp_no_key.json()["status"] == "queued"
    or_mock.assert_not_called()
    _, _, _, no_key_body = decode_sent_email(smtp_no_key_mock)
    assert "Texto de fallback sem chave OpenRouter." in no_key_body


def test_send_notification_rolls_back_dedup_when_smtp_fails_or_unconfigured_allowing_retry(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    user = fake_db.add_user(
        email="retry@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="approved",
    )
    payload = _notification_payload(
        user_id=user["id"],
        edital_url="https://oportunidades.sigepe.gov.br/edital/smtp-retry",
        summary="Resumo pronto do edital.",
    )

    # SMTP não configurado -> 503 sem gravar em notifications
    monkeypatch.setenv("SCRAPY_MAIL_USER", "")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "")
    no_smtp_resp = client.post(
        "/api/internal/notifications/send",
        headers=INTERNAL_HEADERS,
        json=payload,
    )
    assert no_smtp_resp.status_code == 503
    assert fake_db.notifications == []

    # SMTP configurado mas falha ao enviar -> 503 e desfaz registro em notifications
    monkeypatch.setenv("SCRAPY_MAIL_USER", "noreply@govoportunidades.test")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "smtp-secret-pass")
    with patch("smtplib.SMTP", side_effect=smtplib.SMTPException("SMTP indisponível")):
        fail_resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=payload,
        )
    assert fail_resp.status_code == 503
    assert fake_db.notifications == []

    # Retentativa posterior com SMTP saudável envia o e-mail e registra deduplicação
    with patch("smtplib.SMTP") as smtp_ok_mock:
        retry_resp = client.post(
            "/api/internal/notifications/send",
            headers=INTERNAL_HEADERS,
            json=payload,
        )
    assert retry_resp.status_code == 202
    assert retry_resp.json()["status"] == "queued"
    assert len(fake_db.notifications) == 1
    _, recipients, _, body = decode_sent_email(smtp_ok_mock)
    assert recipients == ["retry@gov.br"]
    assert "Resumo pronto do edital." in body


