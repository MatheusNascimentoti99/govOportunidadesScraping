"""
Testes HTTP do painel administrativo de Usuários – tests/test_admin_api.py
==========================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db` sobrescrito
por `FakeUsersDB` e `smtplib.SMTP` mockado na fronteira externa de e-mail.
"""
from __future__ import annotations

from email import message_from_string
from email.header import decode_header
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
    status: str = "active",
    password: str = "senha-segura-123",
) -> dict:
    user = fake_db.add_user(
        email=email,
        password_hash=hash_password(password),
        role=role,
        status=status,
    )
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return user


# ─────────────────────────────────────────────────────────────────────────────
# Slice 1: Autorização e listagem de Usuários (GET /api/admin/users)
# ─────────────────────────────────────────────────────────────────────────────

def test_admin_list_users_requires_authentication(client: TestClient):
    resp = client.get("/api/admin/users")
    assert resp.status_code == 401


def test_admin_list_users_forbids_common_user(client: TestClient, fake_db: FakeUsersDB):
    _login_as(client, fake_db, email="comum@gov.br", role="user", status="active")

    resp = client.get("/api/admin/users")
    assert resp.status_code == 403
    assert "admin" in resp.json()["detail"].lower()


def test_admin_list_users_returns_users_in_all_statuses(client: TestClient, fake_db: FakeUsersDB):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    fake_db.add_user("pendente@gov.br", hash_password("senha-segura-123"), role="user", status="pending")
    fake_db.add_user("ativo@gov.br", hash_password("senha-segura-123"), role="user", status="active")
    fake_db.add_user("recusado@gov.br", hash_password("senha-segura-123"), role="user", status="rejected")
    fake_db.add_user("desativado@gov.br", hash_password("senha-segura-123"), role="user", status="disabled")

    resp = client.get("/api/admin/users")

    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 5
    by_email = {u["email"]: u for u in data["users"]}
    assert by_email["admin@gov.br"]["role"] == "admin"
    assert by_email["admin@gov.br"]["status"] == "active"
    assert by_email["pendente@gov.br"]["status"] == "pending"
    assert by_email["ativo@gov.br"]["status"] == "active"
    assert by_email["recusado@gov.br"]["status"] == "rejected"
    assert by_email["desativado@gov.br"]["status"] == "disabled"
    assert "created_at" in by_email["pendente@gov.br"]
    assert "updated_at" in by_email["pendente@gov.br"]


# ─────────────────────────────────────────────────────────────────────────────
# Slice 2: Aprovação de Usuário pendente + e-mail SMTP + login habilitado
# ─────────────────────────────────────────────────────────────────────────────

def test_approve_user_requires_admin(client: TestClient, fake_db: FakeUsersDB):
    pending = fake_db.add_user("pendente@gov.br", hash_password("senha-segura-123"), status="pending")

    unauth = client.post(f"/api/admin/users/{pending['id']}/approve")
    assert unauth.status_code == 401

    _login_as(client, fake_db, email="comum@gov.br", role="user", status="active")
    forbidden = client.post(f"/api/admin/users/{pending['id']}/approve")
    assert forbidden.status_code == 403


def test_admin_approves_pending_user_sends_email_with_panel_link_and_enables_login(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    pending = fake_db.add_user("novo@gov.br", hash_password("senha-segura-123"), status="pending")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{pending['id']}/approve")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == pending["id"]
    assert body["email"] == "novo@gov.br"
    assert body["status"] == "active"

    sender, recipients, subject, email_body = _decode_sent_email(smtp_mock)
    assert sender == "noreply@govoportunidades.test"
    assert recipients == ["novo@gov.br"]
    assert "aprovad" in subject.lower()
    assert "aprovad" in email_body.lower()
    assert "https://painel.govoportunidades.test" in email_body

    # Usuário aprovado passa a conseguir fazer login normalmente
    client.post("/api/auth/logout")
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "novo@gov.br", "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["email"] == "novo@gov.br"
    assert login_resp.json()["status"] == "active"


def test_approve_nonexistent_user_returns_404_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/admin/users/9999/approve")

    assert resp.status_code == 404
    smtp_mock.assert_not_called()


@pytest.mark.parametrize("initial_status", ["active", "rejected", "disabled"])
def test_approve_non_pending_user_returns_409_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
    initial_status: str,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    target = fake_db.add_user(
        f"{initial_status}@gov.br",
        hash_password("senha-segura-123"),
        status=initial_status,
    )

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/approve")

    assert resp.status_code == 409
    smtp_mock.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 3: Recusa de Usuário pendente + e-mail SMTP + login bloqueado
# ─────────────────────────────────────────────────────────────────────────────

def test_reject_user_requires_admin(client: TestClient, fake_db: FakeUsersDB):
    pending = fake_db.add_user("pendente@gov.br", hash_password("senha-segura-123"), status="pending")

    unauth = client.post(f"/api/admin/users/{pending['id']}/reject")
    assert unauth.status_code == 401

    _login_as(client, fake_db, email="comum@gov.br", role="user", status="active")
    forbidden = client.post(f"/api/admin/users/{pending['id']}/reject")
    assert forbidden.status_code == 403


def test_admin_rejects_pending_user_sends_email_and_blocks_login(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    pending = fake_db.add_user("recusado@gov.br", hash_password("senha-segura-123"), status="pending")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{pending['id']}/reject")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == pending["id"]
    assert body["status"] == "rejected"

    sender, recipients, subject, email_body = _decode_sent_email(smtp_mock)
    assert sender == "noreply@govoportunidades.test"
    assert recipients == ["recusado@gov.br"]
    assert "cadastro" in subject.lower()
    assert "recusad" in email_body.lower()

    # Usuário recusado tem o acesso bloqueado no login
    client.post("/api/auth/logout")
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "recusado@gov.br", "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 403
    assert "recusado" in login_resp.json()["detail"].lower()


def test_reject_nonexistent_user_returns_404_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/admin/users/9999/reject")

    assert resp.status_code == 404
    smtp_mock.assert_not_called()


@pytest.mark.parametrize("initial_status", ["active", "rejected", "disabled"])
def test_reject_non_pending_user_returns_409_without_sending_email(
    client: TestClient,
    fake_db: FakeUsersDB,
    initial_status: str,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    target = fake_db.add_user(
        f"{initial_status}@gov.br",
        hash_password("senha-segura-123"),
        status=initial_status,
    )

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/reject")

    assert resp.status_code == 409
    smtp_mock.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 4: Desativação de Usuário ativo + bloqueio imediato de acesso
# ─────────────────────────────────────────────────────────────────────────────

def test_disable_user_requires_admin(client: TestClient, fake_db: FakeUsersDB):
    active_user = fake_db.add_user("ativo@gov.br", hash_password("senha-segura-123"), status="active")

    unauth = client.post(f"/api/admin/users/{active_user['id']}/disable")
    assert unauth.status_code == 401

    _login_as(client, fake_db, email="comum@gov.br", role="user", status="active")
    forbidden = client.post(f"/api/admin/users/{active_user['id']}/disable")
    assert forbidden.status_code == 403


def test_admin_disables_active_user_blocks_login_and_revokes_existing_session(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    # Usuário ativo obtém cookie de sessão antes de ser desativado
    target = _login_as(client, fake_db, email="ativo@gov.br", role="user", status="active")
    user_cookie = client.cookies.get("access_token")
    assert user_cookie

    # Admin faz login e desativa o Usuário ativo
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(f"/api/admin/users/{target['id']}/disable")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == target["id"]
    assert body["status"] == "disabled"
    smtp_mock.assert_not_called()

    # Sessão prévia do Usuário desativado é invalidada
    client.cookies.set("access_token", user_cookie)
    assert client.get("/api/auth/me").status_code == 401

    # Novo login do Usuário desativado é bloqueado
    client.cookies.clear()
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "ativo@gov.br", "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 403
    assert "desativado" in login_resp.json()["detail"].lower()


def test_admin_cannot_disable_own_account(client: TestClient, fake_db: FakeUsersDB):
    admin = _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")

    resp = client.post(f"/api/admin/users/{admin['id']}/disable")
    assert resp.status_code == 409
    assert "próprio" in resp.json()["detail"].lower()


def test_disable_nonexistent_user_returns_404(client: TestClient, fake_db: FakeUsersDB):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")

    resp = client.post("/api/admin/users/9999/disable")
    assert resp.status_code == 404


@pytest.mark.parametrize("initial_status", ["pending", "rejected", "disabled"])
def test_disable_non_active_user_returns_409(
    client: TestClient,
    fake_db: FakeUsersDB,
    initial_status: str,
):
    _login_as(client, fake_db, email="admin@gov.br", role="admin", status="active")
    target = fake_db.add_user(
        f"{initial_status}@gov.br",
        hash_password("senha-segura-123"),
        status=initial_status,
    )

    resp = client.post(f"/api/admin/users/{target['id']}/disable")
    assert resp.status_code == 409
