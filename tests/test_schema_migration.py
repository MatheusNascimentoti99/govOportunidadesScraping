"""
Testes da migração idempotente de schema PostgreSQL – tests/test_schema_migration.py
====================================================================================
Exercita diretamente `_ensure_schema(conn)` sobre uma conexão/cursor de teste que
simula as regras de constraint CHECK do PostgreSQL para a tabela `users`, validando:
- Criação da tabela `users` já com `CHECK (status IN ('pending', 'approved', 'rejected'))`.
- Ordem obrigatória em bancos legados: remover a constraint `CHECK` anterior antes de
  converter `active -> approved` e `disabled -> rejected`, e recriar a constraint com os
  três status canônicos.
- Idempotência ao executar `_ensure_schema(conn)` repetidamente.
"""
from __future__ import annotations

import re
from typing import Any

from api.app.models import _ensure_schema


def _extract_status_check_values(sql: str) -> set[str] | None:
    match = re.search(r"CHECK\s*\(\s*status\s+IN\s*\(([^)]+)\)\s*\)", sql, flags=re.IGNORECASE)
    if not match:
        return None
    return set(re.findall(r"'([^']+)'", match.group(1)))


class SchemaMigrationFakeCursor:
    def __init__(self, conn: "SchemaMigrationFakeConnection") -> None:
        self._conn = conn

    def __enter__(self) -> "SchemaMigrationFakeCursor":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> None:
        sql = " ".join(query.strip().split())
        sql_upper = sql.upper()
        self._conn.executed_sql.append(sql)

        if sql_upper.startswith("CREATE TABLE IF NOT EXISTS USERS"):
            if not self._conn.users_table_exists:
                self._conn.users_table_exists = True
                allowed = _extract_status_check_values(sql)
                if allowed is None:
                    raise RuntimeError("CREATE TABLE users sem CHECK de status.")
                self._conn.status_check_values = allowed
            return

        if sql_upper.startswith("ALTER TABLE USERS DROP CONSTRAINT"):
            if "IF EXISTS" not in sql_upper and self._conn.status_check_values is None:
                raise RuntimeError("Constraint users_status_check não existe.")
            if "USERS_STATUS_CHECK" in sql_upper:
                self._conn.status_check_values = None
            return

        if sql_upper.startswith("ALTER TABLE USERS ADD CONSTRAINT USERS_STATUS_CHECK"):
            if self._conn.status_check_values is not None:
                raise RuntimeError("Constraint users_status_check já existe.")
            allowed = _extract_status_check_values(sql)
            if allowed is None:
                raise RuntimeError("ADD CONSTRAINT sem CHECK (status IN (...)).")
            for row in self._conn.rows:
                if row["status"] not in allowed:
                    raise RuntimeError(
                        f"Constraint users_status_check violada pelo status existente: {row['status']}"
                    )
            self._conn.status_check_values = allowed
            return

        if sql_upper.startswith("UPDATE USERS SET STATUS"):
            if "CASE" in sql_upper:
                for row in self._conn.rows:
                    if row["status"] == "active":
                        self._set_row_status(row, "approved")
                    elif row["status"] == "disabled":
                        self._set_row_status(row, "rejected")
                return

            match = re.search(
                r"SET\s+STATUS\s*=\s*'([^']+)'(?:\s*,\s*[^W]+)?\s+WHERE\s+STATUS\s*=\s*'([^']+)'",
                sql,
                flags=re.IGNORECASE,
            )
            if not match:
                raise RuntimeError(f"UPDATE de migração não reconhecido: {sql}")
            new_status, old_status = match.group(1), match.group(2)
            for row in self._conn.rows:
                if row["status"] == old_status:
                    self._set_row_status(row, new_status)
            return

        if (
            sql_upper.startswith("ALTER TABLE USERS ADD COLUMN")
            or sql_upper.startswith("CREATE TABLE IF NOT EXISTS")
            or sql_upper.startswith("CREATE INDEX IF NOT EXISTS")
        ):
            return

        raise RuntimeError(f"Comando SQL inesperado em _ensure_schema: {sql}")

    def _set_row_status(self, row: dict[str, Any], new_status: str) -> None:
        if (
            self._conn.status_check_values is not None
            and new_status not in self._conn.status_check_values
        ):
            raise RuntimeError(
                f"Violação da constraint users_status_check ao gravar status='{new_status}' "
                f"(permitidos: {sorted(self._conn.status_check_values)})"
            )
        row["status"] = new_status


class SchemaMigrationFakeConnection:
    def __init__(
        self,
        *,
        users_table_exists: bool = False,
        status_check_values: set[str] | None = None,
        rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.users_table_exists = users_table_exists
        self.status_check_values = status_check_values
        self.rows = rows or []
        self.executed_sql: list[str] = []
        self.commits = 0

    def cursor(self) -> SchemaMigrationFakeCursor:
        return SchemaMigrationFakeCursor(self)

    def commit(self) -> None:
        self.commits += 1


def test_ensure_schema_creates_users_table_with_three_canonical_statuses():
    conn = SchemaMigrationFakeConnection(users_table_exists=False)

    _ensure_schema(conn)

    assert conn.users_table_exists is True
    assert conn.status_check_values == {"pending", "approved", "rejected"}
    assert conn.commits == 1

    create_users_sql = next(
        sql for sql in conn.executed_sql if sql.upper().startswith("CREATE TABLE IF NOT EXISTS USERS")
    )
    assert _extract_status_check_values(create_users_sql) == {"pending", "approved", "rejected"}


def test_ensure_schema_migrates_legacy_statuses_in_required_order_and_is_idempotent():
    conn = SchemaMigrationFakeConnection(
        users_table_exists=True,
        status_check_values={"pending", "active", "rejected", "disabled"},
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
    assert conn.status_check_values == {"pending", "approved", "rejected"}
    assert conn.commits == 1

    # Reexecução idempotente sobre banco já migrado
    _ensure_schema(conn)

    by_email_after = {row["email"]: row["status"] for row in conn.rows}
    assert by_email_after == {
        "admin@gov.br": "approved",
        "pendente@gov.br": "pending",
        "recusado@gov.br": "rejected",
        "desativado@gov.br": "rejected",
    }
    assert conn.status_check_values == {"pending", "approved", "rejected"}
    assert conn.commits == 2
