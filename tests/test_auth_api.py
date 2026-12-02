"""
Testes HTTP do ciclo de autenticação e cadastro de Usuários – tests/test_auth_api.py
====================================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db` sobrescrito
por um banco em memória compatível com a interface psycopg2 para a tabela `users`.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email import message_from_string
from email.header import decode_header
import hashlib
import re
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi.testclient import TestClient

from api.app.auth import hash_password
from tests.conftest import FakeUsersDB


# ─────────────────────────────────────────────────────────────────────────────
# Slice 1: Cadastro de Usuário (POST /api/auth/register)
# ─────────────────────────────────────────────────────────────────────────────

def test_register_creates_pending_user_with_hashed_password(client: TestClient, fake_db: FakeUsersDB):
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "Novo.Usuario@Exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )

    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "novo.usuario@exemplo.com"
    assert data["role"] == "user"
    assert data["status"] == "pending"
    assert "aprovação" in data["message"].lower()

    stored = fake_db.by_email["novo.usuario@exemplo.com"]
    assert stored["password_hash"] != "senha-segura-123"
    assert stored["password_hash"].startswith("$2")


def test_register_rejects_duplicate_email_case_insensitive(client: TestClient):
    first = client.post(
        "/api/auth/register",
        json={
            "email": "pesquisador@gov.br",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    assert first.status_code == 201

    duplicate = client.post(
        "/api/auth/register",
        json={
            "email": "PESQUISADOR@gov.br",
            "password": "outra-senha-456",
            "password_confirmation": "outra-senha-456",
        },
    )
    assert duplicate.status_code == 409
    assert "cadastrado" in duplicate.json()["detail"].lower()


def test_register_rejects_invalid_email(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "nao-e-um-email",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    assert resp.status_code == 422


def test_register_rejects_short_password(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "valido@exemplo.com",
            "password": "123",
            "password_confirmation": "123",
        },
    )
    assert resp.status_code == 422


def test_register_rejects_password_exceeding_72_utf8_bytes(client: TestClient):
    long_password = "á" * 37  # 37 chars, 74 UTF-8 bytes
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "bytes@exemplo.com",
            "password": long_password,
            "password_confirmation": long_password,
        },
    )
    assert resp.status_code == 422


def test_register_rejects_missing_password_confirmation(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={"email": "semconfirmacao@exemplo.com", "password": "senha-segura-123"},
    )
    assert resp.status_code == 422


def test_register_rejects_mismatched_password_confirmation(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "divergente@exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "outra-senha-456",
        },
    )
    assert resp.status_code == 422
    assert any("coincidem" in err.get("msg", "").lower() for err in resp.json()["detail"])


# ─────────────────────────────────────────────────────────────────────────────
# Slice 2: Login e bloqueio por status (POST /api/auth/login)
# ─────────────────────────────────────────────────────────────────────────────

def test_login_blocks_pending_user_with_clear_message(client: TestClient):
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "pendente@exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    assert reg.status_code == 201

    resp = client.post(
        "/api/auth/login",
        json={"email": "pendente@exemplo.com", "password": "senha-segura-123"},
    )
    assert resp.status_code == 403
    assert "pendente" in resp.json()["detail"].lower()
    assert "access_token" not in resp.cookies


@pytest.mark.parametrize(
    ("user_status", "expected_fragment"),
    [
        ("rejected", "recusado"),
        ("disabled", "desativado"),
    ],
)
def test_login_blocks_rejected_and_disabled_users(
    client: TestClient,
    fake_db: FakeUsersDB,
    user_status: str,
    expected_fragment: str,
):
    reg = client.post(
        "/api/auth/register",
        json={
            "email": f"{user_status}@exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    assert reg.status_code == 201
    fake_db.by_email[f"{user_status}@exemplo.com"]["status"] = user_status

    resp = client.post(
        "/api/auth/login",
        json={"email": f"{user_status}@exemplo.com", "password": "senha-segura-123"},
    )
    assert resp.status_code == 403
    assert expected_fragment in resp.json()["detail"].lower()
    assert "access_token" not in resp.cookies


def test_login_rejects_wrong_password_even_for_pending_user(client: TestClient):
    client.post(
        "/api/auth/register",
        json={
            "email": "sigilo@exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    resp = client.post(
        "/api/auth/login",
        json={"email": "sigilo@exemplo.com", "password": "senha-errada-999"},
    )
    assert resp.status_code == 401
    assert "inválidos" in resp.json()["detail"].lower()


def test_login_active_user_sets_httponly_jwt_cookie(client: TestClient, fake_db: FakeUsersDB):
    client.post(
        "/api/auth/register",
        json={
            "email": "Ativo@Exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    fake_db.by_email["ativo@exemplo.com"]["status"] = "active"

    resp = client.post(
        "/api/auth/login",
        json={"email": "ativo@exemplo.com", "password": "senha-segura-123"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["email"] == "ativo@exemplo.com"
    assert data["role"] == "user"
    assert data["status"] == "active"

    set_cookie_header = resp.headers.get("set-cookie", "")
    assert "access_token=" in set_cookie_header
    assert "httponly" in set_cookie_header.lower()
    assert "samesite=lax" in set_cookie_header.lower()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 3: Sessão autenticada (GET /api/auth/me) e Logout (POST /api/auth/logout)
# ─────────────────────────────────────────────────────────────────────────────

def test_me_requires_authenticated_cookie(client: TestClient):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_me_returns_authenticated_user_after_login_and_clears_on_logout(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    client.post(
        "/api/auth/register",
        json={
            "email": "sessao@exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    fake_db.by_email["sessao@exemplo.com"]["status"] = "active"

    login_resp = client.post(
        "/api/auth/login",
        json={"email": "sessao@exemplo.com", "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 200

    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "sessao@exemplo.com"
    assert me_resp.json()["role"] == "user"
    assert me_resp.json()["status"] == "active"

    logout_resp = client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    assert "encerrada" in logout_resp.json()["message"].lower()

    after_logout = client.get("/api/auth/me")
    assert after_logout.status_code == 401


def test_me_rejects_tampered_cookie(client: TestClient):
    client.cookies.set("access_token", "token.invalido.adulterado")
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_me_rejects_user_disabled_after_login(client: TestClient, fake_db: FakeUsersDB):
    client.post(
        "/api/auth/register",
        json={
            "email": "revogado@exemplo.com",
            "password": "senha-segura-123",
            "password_confirmation": "senha-segura-123",
        },
    )
    fake_db.by_email["revogado@exemplo.com"]["status"] = "active"

    login_resp = client.post(
        "/api/auth/login",
        json={"email": "revogado@exemplo.com", "password": "senha-segura-123"},
    )
    assert login_resp.status_code == 200

    fake_db.by_email["revogado@exemplo.com"]["status"] = "disabled"

    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# Slice 4: Bootstrap automático do Admin inicial na inicialização da API
# ─────────────────────────────────────────────────────────────────────────────

@contextmanager
def _app_with_fake_db(fake_db: FakeUsersDB):
    from api.app.app import app
    from api.app.models import get_db

    def override_get_db():
        yield fake_db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


def test_startup_provisions_initial_admin_and_allows_immediate_login(
    monkeypatch: pytest.MonkeyPatch,
    auth_env: None,
    fake_db: FakeUsersDB,
):
    monkeypatch.setenv("ADMIN_EMAIL", "Admin@Gov.br")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-super-secreta-123")

    with _app_with_fake_db(fake_db) as app:
        with TestClient(app) as c:
            login_resp = c.post(
                "/api/auth/login",
                json={"email": "admin@gov.br", "password": "admin-super-secreta-123"},
            )
            assert login_resp.status_code == 200
            assert login_resp.json()["email"] == "admin@gov.br"
            assert login_resp.json()["role"] == "admin"
            assert login_resp.json()["status"] == "active"

            me_resp = c.get("/api/auth/me")
            assert me_resp.status_code == 200
            assert me_resp.json()["role"] == "admin"


def test_startup_admin_bootstrap_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
    auth_env: None,
    fake_db: FakeUsersDB,
):
    monkeypatch.setenv("ADMIN_EMAIL", "admin@gov.br")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-super-secreta-123")

    with _app_with_fake_db(fake_db) as app:
        with TestClient(app):
            pass
        with TestClient(app) as c:
            assert len(fake_db.by_id) == 1
            resp = c.post(
                "/api/auth/login",
                json={"email": "admin@gov.br", "password": "admin-super-secreta-123"},
            )
            assert resp.status_code == 200
            assert resp.json()["role"] == "admin"


# ─────────────────────────────────────────────────────────────────────────────
# Slice 5: Solicitação de recuperação de senha (POST /api/auth/forgot-password)
# ─────────────────────────────────────────────────────────────────────────────

def _decode_reset_email(smtp_mock: MagicMock) -> tuple[str, list[str], str, str]:
    server = smtp_mock.return_value.__enter__.return_value
    assert server.sendmail.call_count == 1
    sender, recipients, raw_message = server.sendmail.call_args.args
    msg = message_from_string(raw_message)
    parts = decode_header(msg["Subject"])
    subject = "".join(
        chunk.decode(charset or "utf-8") if isinstance(chunk, bytes) else chunk
        for chunk, charset in parts
    )
    payload = msg.get_payload(decode=True)
    body = payload.decode("utf-8") if isinstance(payload, bytes) else str(payload)
    return sender, recipients, subject, body


@pytest.mark.parametrize(
    ("role", "user_status"),
    [
        ("user", "active"),
        ("user", "pending"),
        ("admin", "active"),
    ],
)
def test_forgot_password_sends_reset_link_and_stores_sha256_hash_for_eligible_users(
    client: TestClient,
    fake_db: FakeUsersDB,
    role: str,
    user_status: str,
):
    email = f"{role}.{user_status}@gov.br"
    user = fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-segura-123"),
        role=role,
        status=user_status,
    )

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/auth/forgot-password", json={"email": email.upper()})

    assert resp.status_code == 200
    assert "se este e-mail estiver cadastrado" in resp.json()["message"].lower()

    sender, recipients, subject, body = _decode_reset_email(smtp_mock)
    assert sender == "noreply@govoportunidades.test"
    assert recipients == [email]
    assert "senha" in subject.lower()

    match = re.search(
        r"https://painel\.govoportunidades\.test/redefinir-senha\?token=([A-Za-z0-9_\-]+)",
        body,
    )
    assert match is not None
    raw_token = match.group(1)
    assert len(raw_token) >= 32

    assert len(fake_db.password_reset_tokens) == 1
    stored = fake_db.password_reset_tokens[0]
    assert stored["user_id"] == user["id"]
    assert stored["token_hash"] != raw_token
    assert stored["token_hash"] == hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    assert stored["used_at"] is None

    ttl = stored["expires_at"] - stored["created_at"]
    assert timedelta(minutes=59) <= ttl <= timedelta(minutes=61)
    assert fake_db.by_email[email]["status"] == user_status


@pytest.mark.parametrize("ineligible_status", ["rejected", "disabled", None])
def test_forgot_password_returns_generic_200_without_token_or_email_for_ineligible_or_unknown(
    client: TestClient,
    fake_db: FakeUsersDB,
    ineligible_status: str | None,
):
    email = "bloqueado@gov.br" if ineligible_status else "inexistente@gov.br"
    if ineligible_status is not None:
        fake_db.add_user(
            email=email,
            password_hash=hash_password("senha-segura-123"),
            role="user",
            status=ineligible_status,
        )

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/auth/forgot-password", json={"email": email})

    assert resp.status_code == 200
    assert "se este e-mail estiver cadastrado" in resp.json()["message"].lower()
    assert fake_db.password_reset_tokens == []
    smtp_mock.assert_not_called()


def test_forgot_password_respects_60s_cooldown_and_returns_generic_200(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    fake_db.add_user(
        email="cooldown@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="active",
    )

    with patch("smtplib.SMTP") as first_smtp:
        first_resp = client.post("/api/auth/forgot-password", json={"email": "cooldown@gov.br"})
    assert first_resp.status_code == 200
    assert len(fake_db.password_reset_tokens) == 1
    assert first_smtp.return_value.__enter__.return_value.sendmail.call_count == 1

    with patch("smtplib.SMTP") as second_smtp:
        second_resp = client.post("/api/auth/forgot-password", json={"email": "cooldown@gov.br"})
    assert second_resp.status_code == 200
    assert second_resp.json()["message"] == first_resp.json()["message"]
    assert len(fake_db.password_reset_tokens) == 1
    second_smtp.assert_not_called()


def test_forgot_password_after_cooldown_invalidates_previous_open_tokens(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    user = fake_db.add_user(
        email="reemissao@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="active",
    )
    old_created = datetime.now(timezone.utc) - timedelta(seconds=90)
    old_token = fake_db.add_password_reset_token(
        user_id=user["id"],
        token_hash=hashlib.sha256(b"token-antigo").hexdigest(),
        expires_at=old_created + timedelta(hours=1),
        created_at=old_created,
    )

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/auth/forgot-password", json={"email": "reemissao@gov.br"})

    assert resp.status_code == 200
    assert smtp_mock.return_value.__enter__.return_value.sendmail.call_count == 1
    assert len(fake_db.password_reset_tokens) == 2
    assert old_token["used_at"] is not None

    newest = fake_db.password_reset_tokens[-1]
    assert newest["used_at"] is None
    assert newest["token_hash"] != old_token["token_hash"]


def test_forgot_password_returns_503_and_invalidates_new_token_when_smtp_fails(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    fake_db.add_user(
        email="falhasmtp@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="active",
    )

    with patch("smtplib.SMTP", side_effect=OSError("SMTP unreachable")):
        resp = client.post("/api/auth/forgot-password", json={"email": "falhasmtp@gov.br"})

    assert resp.status_code == 503
    assert "não foi possível enviar" in resp.json()["detail"].lower()
    assert fake_db.password_reset_tokens == []


def test_forgot_password_returns_503_and_invalidates_new_token_when_smtp_unconfigured(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("SCRAPY_MAIL_USER", "")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "")
    fake_db.add_user(
        email="semsmtp@gov.br",
        password_hash=hash_password("senha-segura-123"),
        role="user",
        status="pending",
    )

    resp = client.post("/api/auth/forgot-password", json={"email": "semsmtp@gov.br"})

    assert resp.status_code == 503
    assert "não foi possível enviar" in resp.json()["detail"].lower()
    assert fake_db.password_reset_tokens == []


def test_forgot_password_rejects_invalid_email_format(client: TestClient):
    resp = client.post("/api/auth/forgot-password", json={"email": "email-invalido"})
    assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# Slice 6: Validação prévia do token de redefinição (POST /api/auth/reset-password/validate)
# ─────────────────────────────────────────────────────────────────────────────

def _issue_reset_token_via_api(client: TestClient, email: str) -> str:
    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/auth/forgot-password", json={"email": email})
    assert resp.status_code == 200
    _, _, _, body = _decode_reset_email(smtp_mock)
    match = re.search(
        r"https://painel\.govoportunidades\.test/redefinir-senha\?token=([A-Za-z0-9_\-]+)",
        body,
    )
    assert match is not None
    return match.group(1)


@pytest.mark.parametrize("user_status", ["active", "pending"])
def test_validate_reset_token_accepts_valid_token_for_eligible_users(
    client: TestClient,
    fake_db: FakeUsersDB,
    user_status: str,
):
    email = f"valido.{user_status}@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status=user_status,
    )
    raw_token = _issue_reset_token_via_api(client, email)

    resp = client.post("/api/auth/reset-password/validate", json={"token": raw_token})

    assert resp.status_code == 200
    assert resp.json()["valid"] is True


@pytest.mark.parametrize("payload", [{"token": ""}, {"token": "   "}, {}, {"token": "token-inexistente"}])
def test_validate_reset_token_rejects_missing_or_unknown_token(
    client: TestClient,
    payload: dict[str, str],
):
    resp = client.post("/api/auth/reset-password/validate", json=payload)

    assert resp.status_code == 400
    assert "inválido" in resp.json()["detail"].lower()


def test_validate_reset_token_rejects_expired_token(client: TestClient, fake_db: FakeUsersDB):
    user = fake_db.add_user(
        email="expirado@gov.br",
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    fake_db.add_password_reset_token(
        user_id=user["id"],
        token_hash=hashlib.sha256(b"token-expirado").hexdigest(),
        expires_at=expired_at,
        created_at=expired_at - timedelta(hours=1),
    )

    resp = client.post("/api/auth/reset-password/validate", json={"token": "token-expirado"})

    assert resp.status_code == 400
    assert "inválido" in resp.json()["detail"].lower()


def test_validate_reset_token_rejects_already_used_token(client: TestClient, fake_db: FakeUsersDB):
    user = fake_db.add_user(
        email="usado@gov.br",
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    now = datetime.now(timezone.utc)
    fake_db.add_password_reset_token(
        user_id=user["id"],
        token_hash=hashlib.sha256(b"token-usado").hexdigest(),
        expires_at=now + timedelta(hours=1),
        created_at=now,
        used_at=now,
    )

    resp = client.post("/api/auth/reset-password/validate", json={"token": "token-usado"})

    assert resp.status_code == 400
    assert "inválido" in resp.json()["detail"].lower()


@pytest.mark.parametrize("blocked_status", ["rejected", "disabled"])
def test_validate_reset_token_rejects_user_blocked_after_issuance(
    client: TestClient,
    fake_db: FakeUsersDB,
    blocked_status: str,
):
    email = f"bloqueado.{blocked_status}@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)
    fake_db.by_email[email]["status"] = blocked_status

    resp = client.post("/api/auth/reset-password/validate", json={"token": raw_token})

    assert resp.status_code == 400
    assert "inválido" in resp.json()["detail"].lower()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 7: Conclusão da redefinição de senha (POST /api/auth/reset-password)
# ─────────────────────────────────────────────────────────────────────────────

def test_reset_password_updates_password_consumes_token_and_does_not_auto_login(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    email = "redefinicao@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)

    with patch("smtplib.SMTP"):
        resp = client.post(
            "/api/auth/reset-password",
            json={
                "token": raw_token,
                "password": "nova-senha-segura-456",
                "password_confirmation": "nova-senha-segura-456",
            },
        )

    assert resp.status_code == 200
    assert "redefinida" in resp.json()["message"].lower()
    assert "access_token" not in resp.cookies

    # Reutilização do mesmo link falha atomicamente
    reuse_resp = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "password": "outra-senha-789",
            "password_confirmation": "outra-senha-789",
        },
    )
    assert reuse_resp.status_code == 400

    # Validação prévia do token já usado também falha
    validate_after = client.post("/api/auth/reset-password/validate", json={"token": raw_token})
    assert validate_after.status_code == 400

    # Senha antiga não funciona mais; nova senha funciona
    old_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "senha-antiga-123"},
    )
    assert old_login.status_code == 401

    new_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "nova-senha-segura-456"},
    )
    assert new_login.status_code == 200
    assert new_login.json()["email"] == email


def test_reset_password_preserves_pending_status(client: TestClient, fake_db: FakeUsersDB):
    email = "pendente.reset@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="pending",
    )
    raw_token = _issue_reset_token_via_api(client, email)

    with patch("smtplib.SMTP"):
        resp = client.post(
            "/api/auth/reset-password",
            json={
                "token": raw_token,
                "password": "nova-senha-pendente-456",
                "password_confirmation": "nova-senha-pendente-456",
            },
        )

    assert resp.status_code == 200
    assert fake_db.by_email[email]["status"] == "pending"

    login_while_pending = client.post(
        "/api/auth/login",
        json={"email": email, "password": "nova-senha-pendente-456"},
    )
    assert login_while_pending.status_code == 403
    assert "pendente" in login_while_pending.json()["detail"].lower()

    # Após aprovação por um Admin, consegue entrar com a nova senha
    fake_db.by_email[email]["status"] = "active"
    login_after_approval = client.post(
        "/api/auth/login",
        json={"email": email, "password": "nova-senha-pendente-456"},
    )
    assert login_after_approval.status_code == 200


@pytest.mark.parametrize(
    "payload",
    [
        {"token": "qualquer", "password": "1234567", "password_confirmation": "1234567"},
        {"token": "qualquer", "password": "ááá", "password_confirmation": "ááá"},
        {"token": "qualquer", "password": "á" * 37, "password_confirmation": "á" * 37},
        {"token": "qualquer", "password": "nova-senha-123", "password_confirmation": "outra-senha-456"},
        {"token": "qualquer", "password": "nova-senha-123"},
    ],
)
def test_reset_password_rejects_invalid_password_or_confirmation(
    client: TestClient,
    payload: dict[str, str],
):
    resp = client.post("/api/auth/reset-password", json=payload)
    assert resp.status_code == 422


@pytest.mark.parametrize("boundary_password", ["áááá", "á" * 36])
def test_reset_password_accepts_utf8_byte_boundaries_8_and_72(
    client: TestClient,
    fake_db: FakeUsersDB,
    boundary_password: str,
):
    email = f"limite.{len(boundary_password.encode('utf-8'))}@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)

    with patch("smtplib.SMTP"):
        resp = client.post(
            "/api/auth/reset-password",
            json={
                "token": raw_token,
                "password": boundary_password,
                "password_confirmation": boundary_password,
            },
        )

    assert resp.status_code == 200
    login_resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": boundary_password},
    )
    assert login_resp.status_code == 200


@pytest.mark.parametrize("blocked_status", ["rejected", "disabled"])
def test_reset_password_rejects_blocked_user_and_keeps_password_unchanged(
    client: TestClient,
    fake_db: FakeUsersDB,
    blocked_status: str,
):
    email = f"reset.bloqueado.{blocked_status}@gov.br"
    original_hash = hash_password("senha-antiga-123")
    fake_db.add_user(
        email=email,
        password_hash=original_hash,
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)
    fake_db.by_email[email]["status"] = blocked_status

    resp = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "password": "nova-senha-segura-456",
            "password_confirmation": "nova-senha-segura-456",
        },
    )

    assert resp.status_code == 400
    assert fake_db.by_email[email]["password_hash"] == original_hash


def test_reset_password_rejects_expired_token(client: TestClient, fake_db: FakeUsersDB):
    user = fake_db.add_user(
        email="reset.expirado@gov.br",
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    expired_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    fake_db.add_password_reset_token(
        user_id=user["id"],
        token_hash=hashlib.sha256(b"token-expirado-reset").hexdigest(),
        expires_at=expired_at,
        created_at=expired_at - timedelta(hours=1),
    )

    resp = client.post(
        "/api/auth/reset-password",
        json={
            "token": "token-expirado-reset",
            "password": "nova-senha-segura-456",
            "password_confirmation": "nova-senha-segura-456",
        },
    )

    assert resp.status_code == 400


# ─────────────────────────────────────────────────────────────────────────────
# Slice 8: Invalidação imediata de sessões (token_version) e compatibilidade legada
# ─────────────────────────────────────────────────────────────────────────────

def _create_legacy_jwt(user_id: int, email: str, role: str = "user") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=2)).timestamp()),
    }
    return jwt.encode(payload, "test-jwt-secret-key-at-least-32-bytes", algorithm="HS256")


def test_reset_password_invalidates_prior_and_legacy_jwts_and_allows_new_login(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    email = "sessoes.reset@gov.br"
    user = fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )

    login_before = client.post(
        "/api/auth/login",
        json={"email": email, "password": "senha-antiga-123"},
    )
    assert login_before.status_code == 200
    prior_jwt = login_before.cookies.get("access_token")
    assert prior_jwt is not None

    legacy_jwt = _create_legacy_jwt(user_id=user["id"], email=email, role="user")

    # Antes da redefinição, tanto o JWT recém-emitido quanto o JWT legado (sem `tv`) funcionam
    client.cookies.clear()
    client.cookies.set("access_token", prior_jwt)
    assert client.get("/api/auth/me").status_code == 200

    client.cookies.clear()
    client.cookies.set("access_token", legacy_jwt)
    assert client.get("/api/auth/me").status_code == 200

    raw_token = _issue_reset_token_via_api(client, email)
    with patch("smtplib.SMTP"):
        reset_resp = client.post(
            "/api/auth/reset-password",
            json={
                "token": raw_token,
                "password": "nova-senha-segura-456",
                "password_confirmation": "nova-senha-segura-456",
            },
        )
    assert reset_resp.status_code == 200

    # Após a redefinição, todos os JWTs anteriores (com ou sem `tv`) são invalidados imediatamente
    client.cookies.clear()
    client.cookies.set("access_token", prior_jwt)
    assert client.get("/api/auth/me").status_code == 401

    client.cookies.clear()
    client.cookies.set("access_token", legacy_jwt)
    assert client.get("/api/auth/me").status_code == 401

    # Novo login com a nova senha gera sessão válida
    client.cookies.clear()
    login_after = client.post(
        "/api/auth/login",
        json={"email": email, "password": "nova-senha-segura-456"},
    )
    assert login_after.status_code == 200
    new_jwt = login_after.cookies.get("access_token")
    assert new_jwt is not None
    assert new_jwt != prior_jwt

    assert client.get("/api/auth/me").status_code == 200

    # JWT antigo continua inválido mesmo após novo login
    client.cookies.clear()
    client.cookies.set("access_token", prior_jwt)
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("bad_tv", ["1", True, -1])
def test_me_rejects_jwt_with_malformed_token_version(
    client: TestClient,
    fake_db: FakeUsersDB,
    bad_tv,
):
    user = fake_db.add_user(
        email="tv.invalido@gov.br",
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": str(user["id"]),
            "email": user["email"],
            "role": user["role"],
            "tv": bad_tv,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=2)).timestamp()),
        },
        "test-jwt-secret-key-at-least-32-bytes",
        algorithm="HS256",
    )
    client.cookies.set("access_token", token)
    assert client.get("/api/auth/me").status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# Slice 9: E-mail transacional best-effort de confirmação de alteração de senha
# ─────────────────────────────────────────────────────────────────────────────

def test_reset_password_sends_confirmation_email_on_success(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    email = "confirmacao.email@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)

    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post(
            "/api/auth/reset-password",
            json={
                "token": raw_token,
                "password": "nova-senha-segura-456",
                "password_confirmation": "nova-senha-segura-456",
            },
        )

    assert resp.status_code == 200
    sender, recipients, subject, body = _decode_reset_email(smtp_mock)
    assert sender == "noreply@govoportunidades.test"
    assert recipients == [email]
    assert "senha" in subject.lower()
    assert "alterada" in body.lower() or "redefinida" in body.lower()


def test_reset_password_succeeds_best_effort_when_confirmation_email_fails(
    client: TestClient,
    fake_db: FakeUsersDB,
):
    email = "best.effort@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)

    with patch("smtplib.SMTP", side_effect=OSError("SMTP down")):
        resp = client.post(
            "/api/auth/reset-password",
            json={
                "token": raw_token,
                "password": "nova-senha-segura-456",
                "password_confirmation": "nova-senha-segura-456",
            },
        )

    assert resp.status_code == 200

    # A troca não foi desfeita e o token permanece consumido
    reuse = client.post("/api/auth/reset-password/validate", json={"token": raw_token})
    assert reuse.status_code == 400

    login_resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": "nova-senha-segura-456"},
    )
    assert login_resp.status_code == 200


def test_reset_password_succeeds_best_effort_when_smtp_unconfigured(
    client: TestClient,
    fake_db: FakeUsersDB,
    monkeypatch: pytest.MonkeyPatch,
):
    email = "best.effort.semsmtp@gov.br"
    fake_db.add_user(
        email=email,
        password_hash=hash_password("senha-antiga-123"),
        role="user",
        status="active",
    )
    raw_token = _issue_reset_token_via_api(client, email)

    monkeypatch.setenv("SCRAPY_MAIL_USER", "")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "")

    resp = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "password": "nova-senha-segura-456",
            "password_confirmation": "nova-senha-segura-456",
        },
    )
    assert resp.status_code == 200
    assert (
        client.post(
            "/api/auth/login",
            json={"email": email, "password": "nova-senha-segura-456"},
        ).status_code
        == 200
    )




