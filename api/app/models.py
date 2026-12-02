"""
models.py – Camada de banco de dados: conexão, schema e dependency get_db.
"""
from __future__ import annotations

import re
from typing import Generator

import psycopg2
from fastapi import HTTPException, status

from .settings import DATABASE_URL

_CANONICAL_USER_STATUSES = frozenset({"pending", "approved", "rejected"})
_CANONICAL_USER_STATUS_CONSTRAINT = "users_status_check"


def _quote_pg_ident(identifier: str) -> str:
    """Escapa um identificador PostgreSQL com aspas duplas."""
    return '"' + identifier.replace('"', '""') + '"'


def _migrate_users_status_constraint(cur) -> None:
    """Migra idempotentemente status legados ('active'/'disabled') e a constraint CHECK de users."""
    cur.execute(
        """
        SELECT conname, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid = 'users'::regclass
          AND contype = 'c';
        """
    )
    constraints = cur.fetchall()

    status_constraints: list[tuple[str, set[str]]] = []
    for conname, condef in constraints:
        if conname == _CANONICAL_USER_STATUS_CONSTRAINT or re.search(
            r"\bstatus\b", condef or "", flags=re.IGNORECASE
        ):
            values = set(re.findall(r"'([^']+)'", condef or ""))
            status_constraints.append((conname, values))

    already_migrated = (
        len(status_constraints) == 1
        and status_constraints[0][0] == _CANONICAL_USER_STATUS_CONSTRAINT
        and status_constraints[0][1] == _CANONICAL_USER_STATUSES
    )
    if already_migrated:
        return

    for conname, _ in status_constraints:
        cur.execute(
            f"ALTER TABLE users DROP CONSTRAINT IF EXISTS {_quote_pg_ident(conname)};"
        )

    cur.execute(
        """
        UPDATE users
        SET status = CASE status
            WHEN 'active' THEN 'approved'
            WHEN 'disabled' THEN 'rejected'
        END
        WHERE status IN ('active', 'disabled');
        """
    )
    cur.execute(
        """
        ALTER TABLE users
        ADD CONSTRAINT users_status_check
        CHECK (status IN ('pending', 'approved', 'rejected'));
        """
    )


# ─────────────────────────────────────────────────────────────────────────────
# Dependency FastAPI
# ─────────────────────────────────────────────────────────────────────────────

def get_db() -> Generator:
    """Abre uma conexão psycopg2, garante o schema e fecha ao término da request."""
    if not DATABASE_URL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DATABASE_URL não configurada.",
        )
    conn = psycopg2.connect(DATABASE_URL)
    _ensure_schema(conn)
    try:
        yield conn
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Schema DDL (idempotente)
# ─────────────────────────────────────────────────────────────────────────────

def _ensure_schema(conn) -> None:
    """Cria tabelas se não existirem e migra idempotentemente o status de users."""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            SERIAL PRIMARY KEY,
                email         TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'user'
                              CHECK (role IN ('user', 'admin')),
                status        TEXT NOT NULL DEFAULT 'pending'
                              CONSTRAINT users_status_check
                              CHECK (status IN ('pending', 'approved', 'rejected')),
                token_version INTEGER NOT NULL DEFAULT 0,
                created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            ALTER TABLE users
            ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0;
            """
        )
        _migrate_users_status_constraint(cur)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id         SERIAL PRIMARY KEY,
                user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TIMESTAMPTZ NOT NULL,
                used_at    TIMESTAMPTZ NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_user_created
                ON password_reset_tokens (user_id, created_at DESC);
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS interests (
                id           SERIAL PRIMARY KEY,
                user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title        TEXT NOT NULL,
                description  TEXT NOT NULL,
                triage_terms TEXT[] NOT NULL DEFAULT '{}'::TEXT[],
                status       TEXT NOT NULL DEFAULT 'active'
                             CONSTRAINT interests_status_check
                             CHECK (status IN ('active', 'paused')),
                created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_interests_user_id
                ON interests (user_id, id DESC);
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS relevance_evaluations (
                id                  SERIAL PRIMARY KEY,
                edital_url          TEXT NOT NULL,
                interest_id         INTEGER NOT NULL REFERENCES interests(id) ON DELETE CASCADE,
                interest_updated_at TIMESTAMPTZ NOT NULL,
                stage_1_passed      BOOLEAN NOT NULL,
                decision            TEXT NOT NULL
                                    CONSTRAINT relevance_evaluations_decision_check
                                    CHECK (decision IN ('approved', 'rejected')),
                justification       TEXT NOT NULL DEFAULT '',
                evaluated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (edital_url, interest_id, interest_updated_at)
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_relevance_evaluations_interest_version
                ON relevance_evaluations (interest_id, interest_updated_at);
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS subscribers (
                id                SERIAL PRIMARY KEY,
                email             TEXT NOT NULL UNIQUE,
                keywords          TEXT NOT NULL,
                unsubscribe_token TEXT NOT NULL UNIQUE,
                active            BOOLEAN NOT NULL DEFAULT TRUE,
                created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS notification_log (
                id               SERIAL PRIMARY KEY,
                edital_url       TEXT NOT NULL,
                subscriber_email TEXT NOT NULL,
                sent_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (edital_url, subscriber_email)
            );
            """
        )
        conn.commit()


def get_unsubscribe_token_by_email(email: str) -> str | None:
    """Busca o token de desinscrição do assinante ativo no banco de dados a partir do e-mail."""
    if not DATABASE_URL:
        return None
    try:
        conn = psycopg2.connect(DATABASE_URL)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT unsubscribe_token FROM subscribers WHERE email = %s AND active = TRUE LIMIT 1",
                    (email,),
                )
                row = cur.fetchone()
                return row[0] if row else None
        finally:
            conn.close()
    except Exception:
        return None

