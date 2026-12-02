"""
Testes da migração idempotente de schema PostgreSQL – tests/test_schema_migration.py
====================================================================================
Exercita diretamente `_ensure_schema(conn)` sobre uma conexão/cursor de teste que
simula `pg_constraint` e as regras de constraint `CHECK` do PostgreSQL para `users`:
- Criação da tabela `users` já com `CHECK (status IN ('pending', 'approved', 'rejected'))`.
- Ordem obrigatória em bancos legados: remover a constraint `CHECK` anterior (incluindo
  nomes customizados e sintaxe `ANY (ARRAY[...])` do PostgreSQL) antes de converter
  `active -> approved` e `disabled -> rejected`, e recriar `users_status_check`.
- Idempotência sem DDL destrutiva em execuções subsequentes sobre bancos já migrados.
"""
from __future__ import annotations

import re
from typing import Any

import pytest

from api.app.models import _ensure_schema


def _extract_status_check_values(sql: str) -> set[str] | None:
    match = re.search(r"CHECK\s*\(\s*status\s+IN\s*\(([^)]+)\)\s*\)", sql, flags=re.IGNORECASE)
    if not match:
        return None
    return set(re.findall(r"'([^']+)'", match.group(1)))


def _format_pg_check_def(column: str, values: set[str]) -> str:
    formatted = ", ".join(f"'{v}'::text" for v in sorted(values))
    return f"CHECK (({column} = ANY (ARRAY[{formatted}])))"


class SchemaMigrationFakeCursor:
    def __init__(self, conn: "SchemaMigrationFakeConnection") -> None:
        self._conn = conn
        self._result: list[tuple[Any, ...]] = []

    def __enter__(self) -> "SchemaMigrationFakeCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> None:
        sql = " ".join(query.strip().split())
        sql_upper = sql.upper()
        self._conn.executed_sql.append(sql)
        self._result = []

        if sql_upper.startswith("CREATE TABLE IF NOT EXISTS USERS"):
            if not self._conn.users_table_exists:
                self._conn.users_table_exists = True
                allowed = _extract_status_check_values(sql)
                if allowed is None:
                    raise RuntimeError("CREATE TABLE users sem CHECK de status.")
                self._conn.check_constraints["users_role_check"] = (
                    "role",
                    {"user", "admin"},
                )
                self._conn.check_constraints["users_status_check"] = (
                    "status",
                    allowed,
                )
            return

        if sql_upper.startswith("SELECT CONNAME, PG_GET_CONSTRAINTDEF(OID) FROM PG_CONSTRAINT"):
            self._result = [
                (conname, _format_pg_check_def(col, vals))
                for conname, (col, vals) in self._conn.check_constraints.items()
            ]
            return

        if sql_upper.startswith("ALTER TABLE USERS DROP CONSTRAINT"):
            match = re.search(
                r'DROP\s+CONSTRAINT\s+(?:IF\s+EXISTS\s+)?"?([^";\s]+)"?',
                sql,
                flags=re.IGNORECASE,
            )
            if not match:
                raise RuntimeError(f"DROP CONSTRAINT inválido: {sql}")
            conname = match.group(1)
            if "IF EXISTS" not in sql_upper and conname not in self._conn.check_constraints:
                raise RuntimeError(f"Constraint {conname} não existe.")
            self._conn.check_constraints.pop(conname, None)
            return

        if sql_upper.startswith("ALTER TABLE USERS ADD CONSTRAINT USERS_STATUS_CHECK"):
            if "users_status_check" in self._conn.check_constraints:
                raise RuntimeError("Constraint users_status_check já existe.")
            allowed = _extract_status_check_values(sql)
            if allowed is None:
                raise RuntimeError("ADD CONSTRAINT sem CHECK (status IN (...)).")
            for row in self._conn.rows:
                if row["status"] not in allowed:
                    raise RuntimeError(
                        f"Constraint users_status_check violada pelo status existente: {row['status']}"
                    )
            self._conn.check_constraints["users_status_check"] = ("status", allowed)
            return

        if sql_upper.startswith("UPDATE USERS SET STATUS = CASE STATUS"):
            for row in self._conn.rows:
                if row["status"] == "active":
                    self._set_row_status(row, "approved")
                elif row["status"] == "disabled":
                    self._set_row_status(row, "rejected")
            return

        if (
            sql_upper.startswith("ALTER TABLE USERS ADD COLUMN")
            or sql_upper.startswith("CREATE TABLE IF NOT EXISTS")
            or sql_upper.startswith("CREATE INDEX IF NOT EXISTS")
            or sql_upper.startswith("DROP TABLE IF EXISTS")
        ):
            return

        raise RuntimeError(f"Comando SQL inesperado em _ensure_schema: {sql}")

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._result)

    def _set_row_status(self, row: dict[str, Any], new_status: str) -> None:
        for conname, (col, allowed) in self._conn.check_constraints.items():
            if col == "status" and new_status not in allowed:
                raise RuntimeError(
                    f"Violação da constraint {conname} ao gravar status='{new_status}' "
                    f"(permitidos: {sorted(allowed)})"
                )
        row["status"] = new_status


class SchemaMigrationFakeConnection:
    def __init__(
        self,
        *,
        users_table_exists: bool = False,
        check_constraints: dict[str, tuple[str, set[str]]] | None = None,
        rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.users_table_exists = users_table_exists
        self.check_constraints: dict[str, tuple[str, set[str]]] = (
            dict(check_constraints) if check_constraints is not None else {}
        )
        self.rows = rows or []
        self.executed_sql: list[str] = []
        self.commits = 0

    def cursor(self) -> SchemaMigrationFakeCursor:
        return SchemaMigrationFakeCursor(self)

    def commit(self) -> None:
        self.commits += 1


def test_ensure_schema_creates_users_table_with_three_canonical_statuses_without_redundant_ddl():
    conn = SchemaMigrationFakeConnection(users_table_exists=False)

    _ensure_schema(conn)

    assert conn.users_table_exists is True
    assert conn.check_constraints["users_status_check"] == (
        "status",
        {"pending", "approved", "rejected"},
    )
    assert conn.commits == 1

    create_users_sql = next(
        sql for sql in conn.executed_sql if sql.upper().startswith("CREATE TABLE IF NOT EXISTS USERS")
    )
    assert _extract_status_check_values(create_users_sql) == {"pending", "approved", "rejected"}
    assert not any("DROP CONSTRAINT" in sql.upper() for sql in conn.executed_sql)
    assert not any("ADD CONSTRAINT" in sql.upper() for sql in conn.executed_sql)
    assert not any(sql.upper().startswith("UPDATE USERS") for sql in conn.executed_sql)


@pytest.mark.parametrize("legacy_constraint_name", ["users_status_check", "legacy_status_chk"])
def test_ensure_schema_migrates_legacy_statuses_in_required_order_and_skips_ddl_on_rerun(
    legacy_constraint_name: str,
):
    conn = SchemaMigrationFakeConnection(
        users_table_exists=True,
        check_constraints={
            "users_role_check": ("role", {"user", "admin"}),
            legacy_constraint_name: ("status", {"pending", "active", "rejected", "disabled"}),
        },
        rows=[
            {"id": 1, "email": "admin@gov.br", "status": "active"},
            {"id": 2, "email": "pendente@gov.br", "status": "pending"},
            {"id": 3, "email": "recusado@gov.br", "status": "rejected"},
            {"id": 4, "email": "desativado@gov.br", "status": "disabled"},
        ],
    )

    _ensure_schema(conn)

    by_email = {row["email"]: row["status"] for row in conn.rows}
    assert by_email == {
        "admin@gov.br": "approved",
        "pendente@gov.br": "pending",
        "recusado@gov.br": "rejected",
        "desativado@gov.br": "rejected",
    }
    assert conn.check_constraints == {
        "users_role_check": ("role", {"user", "admin"}),
        "users_status_check": ("status", {"pending", "approved", "rejected"}),
    }
    assert conn.commits == 1

    # Segunda execução sobre banco já migrado é idempotente e não executa DROP/UPDATE/ADD
    conn.executed_sql.clear()
    _ensure_schema(conn)

    assert not any("DROP CONSTRAINT" in sql.upper() for sql in conn.executed_sql)
    assert not any("ADD CONSTRAINT" in sql.upper() for sql in conn.executed_sql)
    assert not any(sql.upper().startswith("UPDATE USERS") for sql in conn.executed_sql)
    assert conn.check_constraints["users_status_check"] == (
        "status",
        {"pending", "approved", "rejected"},
    )
    assert conn.commits == 2


def test_ensure_schema_creates_interests_table_with_active_and_paused_status_check():
    conn = SchemaMigrationFakeConnection(users_table_exists=False)

    _ensure_schema(conn)

    create_interests_sql = next(
        sql
        for sql in conn.executed_sql
        if sql.upper().startswith("CREATE TABLE IF NOT EXISTS INTERESTS")
    )
    assert _extract_status_check_values(create_interests_sql) == {"active", "paused"}
    assert "REFERENCES USERS(ID) ON DELETE CASCADE" in create_interests_sql.upper()
    assert any(
        "CREATE INDEX IF NOT EXISTS IDX_INTERESTS_USER_ID" in sql.upper()
        for sql in conn.executed_sql
    )


def test_ensure_schema_creates_notifications_table_and_drops_legacy_tables():
    conn = SchemaMigrationFakeConnection(users_table_exists=False)

    _ensure_schema(conn)

    create_notifications_sql = next(
        (
            sql
            for sql in conn.executed_sql
            if sql.upper().startswith("CREATE TABLE IF NOT EXISTS NOTIFICATIONS")
        ),
        None,
    )
    assert create_notifications_sql is not None
    upper_sql = create_notifications_sql.upper()
    assert "REFERENCES USERS(ID) ON DELETE CASCADE" in upper_sql
    assert "UNIQUE (USER_ID, EDITAL_URL)" in upper_sql

    assert not any(
        sql.upper().startswith("CREATE TABLE IF NOT EXISTS SUBSCRIBERS")
        or sql.upper().startswith("CREATE TABLE IF NOT EXISTS NOTIFICATION_LOG")
        for sql in conn.executed_sql
    )
    assert any("DROP TABLE IF EXISTS NOTIFICATION_LOG" in sql.upper() for sql in conn.executed_sql)
    assert any("DROP TABLE IF EXISTS SUBSCRIBERS" in sql.upper() for sql in conn.executed_sql)


