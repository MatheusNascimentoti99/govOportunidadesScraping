"""
Testes HTTP do ciclo de autenticação e cadastro de Usuários – tests/test_auth_api.py
====================================================================================
Testa o comportamento observável pela fronteira HTTP (TestClient) com `get_db` sobrescrito
por um banco em memória compatível com a interface psycopg2 para a tabela `users`.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient


class FakeUsersCursor:
    """Cursor em memória que executa as operações SQL da tabela `users`."""

    def __init__(self, store: "FakeUsersDB") -> None:
        self._store = store
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> "FakeUsersCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> None:
        sql = " ".join(query.strip().split())
        sql_upper = sql.upper()
        self._result = []

        if sql_upper.startswith("CREATE TABLE"):
            return

        if sql_upper.startswith("INSERT INTO USERS"):
            email, password_hash, role, user_status = params
            if email in self._store.by_email:
                if "ON CONFLICT" in sql_upper:
                    self._result = []
                    return
                raise ValueError(f"Duplicate email: {email}")
            user = self._store.add_user(
                email=email,
                password_hash=password_hash,
                role=role,
                status=user_status,
            )
            if "RETURNING" in sql_upper:
                self._result = [(user["id"], user["email"], user["role"], user["status"])]
            return

        if sql_upper.startswith("SELECT ROLE, STATUS FROM USERS WHERE EMAIL = %S"):
            email = params[0]
            user = self._store.by_email.get(email)
            if user:
                self._result = [(user["role"], user["status"])]
            return

        if sql_upper.startswith("SELECT ID, EMAIL, PASSWORD_HASH, ROLE, STATUS FROM USERS WHERE EMAIL = %S"):
            email = params[0]
            user = self._store.by_email.get(email)
            if user:
                self._result = [
                    (user["id"], user["email"], user["password_hash"], user["role"], user["status"])
                ]
            return

        if sql_upper.startswith("SELECT ID, EMAIL, ROLE, STATUS FROM USERS WHERE ID = %S"):
            user_id = params[0]
            user = self._store.by_id.get(user_id)
            if user:
                self._result = [(user["id"], user["email"], user["role"], user["status"])]
            return

        raise NotImplementedError(f"Query não suportada pelo FakeUsersCursor: {sql}")

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._result[0] if self._result else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)


class FakeUsersDB:
    """Banco em memória para a tabela `users`, expondo a interface de conexão psycopg2."""

    def __init__(self) -> None:
        self._next_id = 1
        self.by_id: dict[int, dict[str, Any]] = {}
        self.by_email: dict[str, dict[str, Any]] = {}

    def add_user(
        self,
        email: str,
        password_hash: str,
        role: str = "user",
        status: str = "pending",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        user = {
            "id": self._next_id,
            "email": email,
            "password_hash": password_hash,
            "role": role,
            "status": status,
            "created_at": now,
            "updated_at": now,
        }
        self._next_id += 1
        self.by_id[user["id"]] = user
        self.by_email[email] = user
        return user

    def cursor(self) -> FakeUsersCursor:
        return FakeUsersCursor(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


@pytest.fixture
def auth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://fake:fake@localhost/fakedb")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-bytes")
    monkeypatch.setenv("ADMIN_EMAIL", "")
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    monkeypatch.setenv("COOKIE_SECURE", "false")


@pytest.fixture
def fake_db() -> FakeUsersDB:
    return FakeUsersDB()


@pytest.fixture
def client(auth_env: None, fake_db: FakeUsersDB):
    from api.app.app import app
    from api.app.models import get_db

    def override_get_db():
        yield fake_db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# ─────────────────────────────────────────────────────────────────────────────
# Slice 1: Cadastro de Usuário (POST /api/auth/register)
# ─────────────────────────────────────────────────────────────────────────────

def test_register_creates_pending_user_with_hashed_password(client: TestClient, fake_db: FakeUsersDB):
    resp = client.post(
        "/api/auth/register",
        json={"email": "Novo.Usuario@Exemplo.com", "password": "senha-segura-123"},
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
        json={"email": "pesquisador@gov.br", "password": "senha-segura-123"},
    )
    assert first.status_code == 201

    duplicate = client.post(
        "/api/auth/register",
        json={"email": "PESQUISADOR@gov.br", "password": "outra-senha-456"},
    )
    assert duplicate.status_code == 409
    assert "cadastrado" in duplicate.json()["detail"].lower()


def test_register_rejects_invalid_email(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={"email": "nao-e-um-email", "password": "senha-segura-123"},
    )
    assert resp.status_code == 422


def test_register_rejects_short_password(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={"email": "valido@exemplo.com", "password": "123"},
    )
    assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# Slice 2: Login e bloqueio por status (POST /api/auth/login)
# ─────────────────────────────────────────────────────────────────────────────

def test_login_blocks_pending_user_with_clear_message(client: TestClient):
    reg = client.post(
        "/api/auth/register",
        json={"email": "pendente@exemplo.com", "password": "senha-segura-123"},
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
        json={"email": f"{user_status}@exemplo.com", "password": "senha-segura-123"},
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
        json={"email": "sigilo@exemplo.com", "password": "senha-segura-123"},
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
        json={"email": "Ativo@Exemplo.com", "password": "senha-segura-123"},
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
        json={"email": "sessao@exemplo.com", "password": "senha-segura-123"},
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
        json={"email": "revogado@exemplo.com", "password": "senha-segura-123"},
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


