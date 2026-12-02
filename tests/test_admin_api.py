"""
Testes HTTP do painel administrativo de Usuários – tests/test_admin_api.py
==========================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db` sobrescrito
por `FakeUsersDB` e `smtplib.SMTP` mockado na fronteira externa de e-mail.
"""
from __future__ import annotations

from email import message_from_string
from email.header import decode_header
import re
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app.auth import hash_password
from tests.conftest import FakeUsersDB


def _decode_mime_header(raw_value: str) -> str:
    parts = decode_header(raw_value)
    decoded = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(charset or "utf-8"))
        else:
            decoded.append(chunk)
    return "".join(decoded)


def _decode_sent_email(smtp_mock: MagicMock) -> tuple[str, list[str], str, str]:
    server = smtp_mock.return_value.__enter__.return_value
    assert server.sendmail.call_count == 1
    sender, recipients, raw_message = server.sendmail.call_args.args
    msg = message_from_string(raw_message)
    subject = _decode_mime_header(msg["Subject"])
    payload = msg.get_payload(decode=True)
    body = payload.decode("utf-8") if isinstance(payload, bytes) else str(payload)
    return sender, recipients, subject, body


def _login_as(
    client: TestClient,
    fake_db: FakeUsersDB,
    *,
    email: str,
    role: str = "admin",
    status: str = "approved",
    password: str = "senha-segura-123",
) -> dict:
    user = fake_db.by_email.get(email)
    if user is None:
        user = fake_db.add_user(
            email=email,
            password_hash=hash_password(password),
            role=role,
            status=status,
        )
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return user


def _issue_reset_token(client: TestClient, email: str) -> str:
    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/auth/forgot-password", json={"email": email})
    assert resp.status_code == 200
    _, _, _, body = _decode_sent_email(smtp_mock)
    match = re.search(
        r"https://painel\.govoportunidades\.test/redefinir-senha\?token=([A-Za-z0-9_\-]+)",
        body,
    )
    assert match is not None
    return match.group(1)


# ─────────────────────────────────────────────────────────────────────────────
# Slice 1: Autorização e listagem de Usuários (GET /api/admin/users)
# ─────────────────────────────────────────────────────────────────────────────

def test_admin_list_users_requires_authentication(client: TestClient):
    resp = client.get("/api/admin/users")
    assert resp.status_code == 401


def test_admin_list_users_forbids_common_user(client: TestClient, fake_db: FakeUsersDB):
    _login_as(client, fake_db, email="comum@gov.br", role="user", status="approved")

    resp = client.get("/api/admin/users")
    assert resp.status_code == 403
    assert "admin" in resp.json()["detail"].lower()


def test_admin_list_users_returns_users_in_all_three_statuses(client: TestClient, fake_db: FakeUsersDB):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    fake_db.add_user("pendente@gov.br", hash_password("senha-segura-123"), role="user", status="pending")
    fake_db.add_user("aprovado@gov.br", hash_password("senha-segura-123"), role="user", status="approved")
    fake_db.add_user("recusado@gov.br", hash_password("senha-segura-123"), role="user", status="rejected")

    resp = client.get("/api/admin/users")

    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 4
    by_email = {u["email"]: u for u in data["users"]}
    assert by_email["admin@gov.br"]["role"] == "admin"
    assert by_email["admin@gov.br"]["status"] == "approved"
    assert by_email["pendente@gov.br"]["status"] == "pending"
    assert by_email["aprovado@gov.br"]["status"] == "approved"
    assert by_email["recusado@gov.br"]["status"] == "rejected"
    assert "created_at" in by_email["pendente@gov.br"]
    assert "updated_at" in by_email["pendente@gov.br"]


# ─────────────────────────────────────────────────────────────────────────────
# Slice 2: Aprovação de Usuário (pending -> approved e rejected -> approved)
# ─────────────────────────────────────────────────────────────────────────────

def test_approve_user_requires_admin(client: TestClient, fake_db: FakeUsersDB):
    pending = fake_db.add_user("pendente@gov.br", hash_password("senha-segura-123"), status="pending")

    unauth = client.post(f"/api/admin/users/{pending['id']}/approve")
    assert unauth.status_code == 401

    _login_as(client, fake_db, email="comum@gov.br", role="user", status="approved")
    forbidden = client.post(f"/api/admin/users/{pending['id']}/approve")
    assert forbidden.status_code == 403


@pytest.mark.parametrize("initial_status", ["pending", "rejected"])
def test_admin_approves_pending_or_rejected_user_sends_email_and_enables_login(
    client: TestClient,
    fake_db: FakeUsersDB,
    initial_status: str,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target = fake_db.add_user(
        f"{initial_status}@gov.br",
        hash_password("senha-segura-123"),
        status=initial_status,
    )
    previous_updated_at = target["updated_at"]

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/approve")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == target["id"]
    assert body["email"] == target["email"]
    assert body["status"] == "approved"
    assert target["updated_at"] >= previous_updated_at

    sender, recipients, subject, email_body = _decode_sent_email(smtp_mock)
    assert sender == "noreply@govoportunidades.test"
    assert recipients == [target["email"]]
    assert "aprovad" in subject.lower()
    assert "aprovad" in email_body.lower()
    assert "https://painel.govoportunidades.test/login" in email_body

    # Usuário aprovado passa a conseguir fazer login normalmente
    client.post("/api/auth/logout")
    login_resp = client.post(
        "/api/auth/login",
        json={"email": target["email"], "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["email"] == target["email"]
    assert login_resp.json()["status"] == "approved"


def test_approve_nonexistent_user_returns_404_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/admin/users/9999/approve")

    assert resp.status_code == 404
    smtp_mock.assert_not_called()


def test_approve_already_approved_user_returns_409_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target = fake_db.add_user("aprovado@gov.br", hash_password("senha-segura-123"), status="approved")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/approve")

    assert resp.status_code == 409
    smtp_mock.assert_not_called()


def test_approve_succeeds_best_effort_when_smtp_fails_or_is_unconfigured(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target_smtp_fail = fake_db.add_user("smtpfail@gov.br", hash_password("senha-segura-123"), status="pending")
    target_no_smtp = fake_db.add_user("nosmtp@gov.br", hash_password("senha-segura-123"), status="rejected")

    with patch("smtplib.SMTP", side_effect=OSError("SMTP unreachable")):
        resp_fail = client.post(f"/api/admin/users/{target_smtp_fail['id']}/approve")
    assert resp_fail.status_code == 200
    assert resp_fail.json()["status"] == "approved"

    monkeypatch.setenv("SCRAPY_MAIL_USER", "")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "")
    resp_unconfigured = client.post(f"/api/admin/users/{target_no_smtp['id']}/approve")
    assert resp_unconfigured.status_code == 200
    assert resp_unconfigured.json()["status"] == "approved"


# ─────────────────────────────────────────────────────────────────────────────
# Slice 3: Recusa de Usuário (pending -> rejected e approved -> rejected)
# ─────────────────────────────────────────────────────────────────────────────

def test_reject_user_requires_admin(client: TestClient, fake_db: FakeUsersDB):
    pending = fake_db.add_user("pendente@gov.br", hash_password("senha-segura-123"), status="pending")

    unauth = client.post(f"/api/admin/users/{pending['id']}/reject")
    assert unauth.status_code == 401

    _login_as(client, fake_db, email="comum@gov.br", role="user", status="approved")
    forbidden = client.post(f"/api/admin/users/{pending['id']}/reject")
    assert forbidden.status_code == 403


@pytest.mark.parametrize("initial_status", ["pending", "approved"])
def test_admin_rejects_pending_or_approved_user_sends_email_and_blocks_login(
    client: TestClient,
    fake_db: FakeUsersDB,
    initial_status: str,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target = fake_db.add_user(
        f"recusar.{initial_status}@gov.br",
        hash_password("senha-segura-123"),
        status=initial_status,
    )
    previous_updated_at = target["updated_at"]

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/reject")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == target["id"]
    assert body["status"] == "rejected"
    assert target["updated_at"] >= previous_updated_at

    sender, recipients, subject, email_body = _decode_sent_email(smtp_mock)
    assert sender == "noreply@govoportunidades.test"
    assert recipients == [target["email"]]
    assert "govoportunidades" in subject.lower()
    assert "recusad" in email_body.lower()

    # Usuário recusado tem o acesso bloqueado no login
    client.post("/api/auth/logout")
    login_resp = client.post(
        "/api/auth/login",
        json={"email": target["email"], "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 403
    assert "recusado" in login_resp.json()["detail"].lower()


def test_admin_cannot_reject_own_access(client: TestClient, fake_db: FakeUsersDB):
    admin = _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{admin['id']}/reject")

    assert resp.status_code == 409
    assert "próprio" in resp.json()["detail"].lower()
    assert fake_db.by_id[admin["id"]]["status"] == "approved"
    smtp_mock.assert_not_called()


def test_reject_nonexistent_user_returns_404_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/admin/users/9999/reject")

    assert resp.status_code == 404
    smtp_mock.assert_not_called()


def test_reject_already_rejected_user_returns_409_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target = fake_db.add_user("recusado@gov.br", hash_password("senha-segura-123"), status="rejected")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/reject")

    assert resp.status_code == 409
    smtp_mock.assert_not_called()


def test_reject_succeeds_best_effort_when_smtp_fails_or_is_unconfigured(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target_smtp_fail = fake_db.add_user("rej.fail@gov.br", hash_password("senha-segura-123"), status="approved")
    target_no_smtp = fake_db.add_user("rej.nosmtp@gov.br", hash_password("senha-segura-123"), status="pending")

    with patch("smtplib.SMTP", side_effect=OSError("SMTP down")):
        resp_fail = client.post(f"/api/admin/users/{target_smtp_fail['id']}/reject")
    assert resp_fail.status_code == 200
    assert resp_fail.json()["status"] == "rejected"

    monkeypatch.setenv("SCRAPY_MAIL_USER", "")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "")
    resp_unconfigured = client.post(f"/api/admin/users/{target_no_smtp['id']}/reject")
    assert resp_unconfigured.status_code == 200
    assert resp_unconfigured.json()["status"] == "rejected"


# ─────────────────────────────────────────────────────────────────────────────
# Slice 4: Remoção da rota /disable e segurança no ciclo approved -> rejected -> approved
# ─────────────────────────────────────────────────────────────────────────────

def test_legacy_disable_endpoint_is_removed(client: TestClient, fake_db: FakeUsersDB):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    target = fake_db.add_user("alvo@gov.br", hash_password("senha-segura-123"), status="approved")

    resp = client.post(f"/api/admin/users/{target['id']}/disable")
    assert resp.status_code in (404, 405)


def test_reject_revokes_session_immediately_and_permanently_invalidates_prior_jwt_after_reapproval(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    # Usuário aprovado faz login e obtém cookie de sessão
    target = _login_as(client, fake_db, email="pesquisador@gov.br", role="user", status="approved")
    old_cookie = client.cookies.get("access_token")
    assert old_cookie is not None
    assert client.get("/api/auth/me").status_code == 200

    # Admin 1 recusa o Usuário aprovado (approved -> rejected)
    client.cookies.clear()
    _login_as(client, fake_db, email="admin1@gov.br", role="admin", status="approved")
    with patch("smtplib.SMTP"):
        reject_resp = client.post(f"/api/admin/users/{target['id']}/reject")
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "rejected"

    # Sessão antiga é derrubada imediatamente
    client.cookies.clear()
    client.cookies.set("access_token", old_cookie)
    assert client.get("/api/auth/me").status_code == 401

    # Admin 2 (diferente do Admin 1) re-aprova o Usuário (rejected -> approved)
    client.cookies.clear()
    _login_as(client, fake_db, email="admin2@gov.br", role="admin", status="approved")
    with patch("smtplib.SMTP"):
        reapprove_resp = client.post(f"/api/admin/users/{target['id']}/approve")
    assert reapprove_resp.status_code == 200
    assert reapprove_resp.json()["status"] == "approved"

    # Cookie anterior continua permanentemente inválido mesmo após re-aprovação
    client.cookies.clear()
    client.cookies.set("access_token", old_cookie)
    assert client.get("/api/auth/me").status_code == 401

    # Novo login restaura acesso completo
    client.cookies.clear()
    new_login = client.post(
        "/api/auth/login",
        json={"email": "pesquisador@gov.br", "password": "senha-segura-123"},
    )
    assert new_login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_reject_invalidates_pending_password_reset_tokens_permanently_even_after_reapproval(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    original_password = "senha-antiga-123"
    target = fake_db.add_user(
        "reset.revogado@gov.br",
        hash_password(original_password),
        role="user",
        status="approved",
    )

    # Usuário solicita link de recuperação de senha enquanto aprovado
    raw_token = _issue_reset_token(client, target["email"])
    assert (
        client.post("/api/auth/reset-password/validate", json={"token": raw_token}).status_code
        == 200
    )

    # Admin recusa o Usuário
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="approved")
    with patch("smtplib.SMTP"):
        reject_resp = client.post(f"/api/admin/users/{target['id']}/reject")
    assert reject_resp.status_code == 200

    # Admin re-aprova o Usuário logo em seguida
    with patch("smtplib.SMTP"):
        reapprove_resp = client.post(f"/api/admin/users/{target['id']}/approve")
    assert reapprove_resp.status_code == 200

    # Token de redefinição emitido antes da recusa continua permanentemente inválido
    validate_after = client.post("/api/auth/reset-password/validate", json={"token": raw_token})
    assert validate_after.status_code == 400

    reset_after = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "password": "nova-senha-indevida-456",
            "password_confirmation": "nova-senha-indevida-456",
        },
    )
    assert reset_after.status_code == 400

    # Senha original permanece intacta e Usuário consegue entrar normalmente
    client.cookies.clear()
    login_resp = client.post(
        "/api/auth/login",
        json={"email": target["email"], "password": original_password},
    )
    assert login_resp.status_code == 200
