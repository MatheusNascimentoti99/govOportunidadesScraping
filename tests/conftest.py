"""
Fixtures e banco em memória compartilhados para testes HTTP da API.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email import message_from_string
from email.header import decode_header
from pathlib import Path
import re
import sys
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

_SCRAPER_ROOT = str(Path(__file__).resolve().parents[1] / "scraper")
if _SCRAPER_ROOT not in sys.path:
    sys.path.insert(0, _SCRAPER_ROOT)


def decode_sent_email(smtp_mock: MagicMock) -> tuple[str, list[str], str, str]:
    """Decodifica remetente, destinatários, assunto e corpo UTF-8 do e-mail enviado via SMTP."""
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


def issue_reset_token_via_api(client: TestClient, email: str) -> str:
    """Solicita recuperação de senha pela fronteira HTTP e extrai o token do e-mail enviado."""
    with patch("smtplib.SMTP") as smtp_mock:
        resp = client.post("/api/auth/forgot-password", json={"email": email})
    assert resp.status_code == 200
    _, _, _, body = decode_sent_email(smtp_mock)
    match = re.search(
        r"https://painel\.govoportunidades\.test/redefinir-senha\?token=([A-Za-z0-9_\-]+)",
        body,
    )
    assert match is not None
    return match.group(1)


def login_as(
    client: TestClient,
    fake_db: "FakeUsersDB",
    *,
    email: str,
    role: str = "user",
    status: str = "approved",
    password: str = "senha-segura-123",
) -> dict[str, Any]:
    """Garante a existência do Usuário no FakeUsersDB e autentica via POST /api/auth/login."""
    from api.app.auth import hash_password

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


def _normalize_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _interest_row(interest: dict[str, Any]) -> tuple[Any, ...]:
    return (
        interest["id"],
        interest["title"],
        interest["description"],
        list(interest["triage_terms"]),
        interest["status"],
        interest["created_at"],
        interest["updated_at"],
    )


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

        if (
            sql_upper.startswith("CREATE TABLE")
            or sql_upper.startswith("CREATE INDEX")
            or sql_upper.startswith("ALTER TABLE")
        ):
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

        if sql_upper.startswith("SELECT ID, EMAIL, ROLE, STATUS FROM USERS WHERE EMAIL = %S"):
            email = params[0]
            user = self._store.by_email.get(email)
            if user:
                self._result = [(user["id"], user["email"], user["role"], user["status"])]
            return

        if sql_upper.startswith(
            "SELECT ID, EMAIL, PASSWORD_HASH, ROLE, STATUS, TOKEN_VERSION FROM USERS WHERE EMAIL = %S"
        ):
            email = params[0]
            user = self._store.by_email.get(email)
            if user:
                self._result = [
                    (
                        user["id"],
                        user["email"],
                        user["password_hash"],
                        user["role"],
                        user["status"],
                        user["token_version"],
                    )
                ]
            return

        if sql_upper.startswith("SELECT ID, EMAIL, ROLE, STATUS, TOKEN_VERSION FROM USERS WHERE ID = %S"):
            user_id = params[0]
            user = self._store.by_id.get(user_id)
            if user:
                self._result = [
                    (
                        user["id"],
                        user["email"],
                        user["role"],
                        user["status"],
                        user["token_version"],
                    )
                ]
            return

        if sql_upper.startswith("SELECT ID, EMAIL, STATUS FROM USERS WHERE ID = %S"):
            user_id = params[0]
            user = self._store.by_id.get(user_id)
            if user:
                self._result = [(user["id"], user["email"], user["status"])]
            return

        if sql_upper.startswith("SELECT ID, EMAIL, ROLE, STATUS FROM USERS WHERE ID = %S"):
            user_id = params[0]
            user = self._store.by_id.get(user_id)
            if user:
                self._result = [(user["id"], user["email"], user["role"], user["status"])]
            return

        if sql_upper.startswith("SELECT ID, EMAIL, ROLE, STATUS, CREATED_AT, UPDATED_AT FROM USERS ORDER BY ID"):
            users = sorted(self._store.by_id.values(), key=lambda u: u["id"])
            self._result = [
                (u["id"], u["email"], u["role"], u["status"], u["created_at"], u["updated_at"])
                for u in users
            ]
            return

        if sql_upper.startswith(
            "UPDATE USERS SET STATUS = %S, TOKEN_VERSION = TOKEN_VERSION + %S, UPDATED_AT = NOW() WHERE ID = %S AND STATUS IN (%S, %S) RETURNING ID, EMAIL, ROLE, STATUS, CREATED_AT, UPDATED_AT"
        ):
            new_status, token_version_increment, user_id, allowed_a, allowed_b = params
            user = self._store.by_id.get(user_id)
            if user and user["status"] in (allowed_a, allowed_b):
                user["status"] = new_status
                user["token_version"] += token_version_increment
                user["updated_at"] = datetime.now(timezone.utc)
                self._result = [
                    (
                        user["id"],
                        user["email"],
                        user["role"],
                        user["status"],
                        user["created_at"],
                        user["updated_at"],
                    )
                ]
            return

        if sql_upper.startswith(
            "UPDATE PASSWORD_RESET_TOKENS SET USED_AT = %S WHERE USER_ID = %S AND USED_AT IS NULL"
        ):
            used_at, user_id = params
            for token_row in self._store.password_reset_tokens:
                if token_row["user_id"] == user_id and token_row["used_at"] is None:
                    token_row["used_at"] = used_at
            return

        if sql_upper.startswith(
            "SELECT CREATED_AT FROM PASSWORD_RESET_TOKENS WHERE USER_ID = %S ORDER BY CREATED_AT DESC LIMIT 1"
        ):
            user_id = params[0]
            matching = [
                t for t in self._store.password_reset_tokens if t["user_id"] == user_id
            ]
            if matching:
                latest = max(matching, key=lambda t: t["created_at"])
                self._result = [(latest["created_at"],)]
            return

        if sql_upper.startswith("INSERT INTO PASSWORD_RESET_TOKENS"):
            user_id, token_hash, expires_at, created_at = params
            token_row = self._store.add_password_reset_token(
                user_id=user_id,
                token_hash=token_hash,
                expires_at=expires_at,
                created_at=created_at,
            )
            if "RETURNING ID" in sql_upper:
                self._result = [(token_row["id"],)]
            return

        if sql_upper.startswith(
            "UPDATE PASSWORD_RESET_TOKENS SET USED_AT = %S WHERE USER_ID = %S AND ID <> %S AND USED_AT IS NULL"
        ):
            used_at, user_id, keep_id = params
            for token_row in self._store.password_reset_tokens:
                if (
                    token_row["user_id"] == user_id
                    and token_row["id"] != keep_id
                    and token_row["used_at"] is None
                ):
                    token_row["used_at"] = used_at
            return

        if sql_upper.startswith("DELETE FROM PASSWORD_RESET_TOKENS WHERE ID = %S"):
            token_id = params[0]
            self._store.password_reset_tokens = [
                t for t in self._store.password_reset_tokens if t["id"] != token_id
            ]
            return

        if sql_upper.startswith(
            "SELECT PRT.ID, PRT.EXPIRES_AT, PRT.USED_AT, U.STATUS FROM PASSWORD_RESET_TOKENS AS PRT JOIN USERS AS U ON U.ID = PRT.USER_ID WHERE PRT.TOKEN_HASH = %S"
        ):
            token_hash = params[0]
            for token_row in self._store.password_reset_tokens:
                if token_row["token_hash"] == token_hash:
                    user = self._store.by_id.get(token_row["user_id"])
                    if user:
                        self._result = [
                            (
                                token_row["id"],
                                token_row["expires_at"],
                                token_row["used_at"],
                                user["status"],
                            )
                        ]
                    break
            return

        if sql_upper.startswith(
            "UPDATE PASSWORD_RESET_TOKENS AS PRT SET USED_AT = %S FROM USERS AS U WHERE PRT.USER_ID = U.ID AND PRT.TOKEN_HASH = %S AND PRT.USED_AT IS NULL AND PRT.EXPIRES_AT > %S AND U.STATUS IN ('APPROVED', 'PENDING') RETURNING PRT.USER_ID, U.EMAIL"
        ):
            used_at, token_hash, now = params
            for token_row in self._store.password_reset_tokens:
                if token_row["token_hash"] != token_hash or token_row["used_at"] is not None:
                    continue
                expires_at = token_row["expires_at"]
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if expires_at <= now:
                    continue
                user = self._store.by_id.get(token_row["user_id"])
                if user and user["status"] in ("approved", "pending"):
                    token_row["used_at"] = used_at
                    self._result = [(user["id"], user["email"])]
                break
            return

        if sql_upper.startswith(
            "UPDATE USERS SET PASSWORD_HASH = %S, TOKEN_VERSION = TOKEN_VERSION + 1, UPDATED_AT = NOW() WHERE ID = %S AND STATUS IN ('APPROVED', 'PENDING') RETURNING ID"
        ):
            password_hash, user_id = params
            user = self._store.by_id.get(user_id)
            if user and user["status"] in ("approved", "pending"):
                user["password_hash"] = password_hash
                user["token_version"] += 1
                user["updated_at"] = datetime.now(timezone.utc)
                self._result = [(user["id"],)]
            return

        if sql_upper.startswith(
            "SELECT ID, TITLE, DESCRIPTION, TRIAGE_TERMS, STATUS, CREATED_AT, UPDATED_AT FROM INTERESTS WHERE USER_ID = %S ORDER BY ID DESC"
        ):
            user_id = params[0]
            matching = sorted(
                (i for i in self._store.interests.values() if i["user_id"] == user_id),
                key=lambda i: i["id"],
                reverse=True,
            )
            self._result = [_interest_row(i) for i in matching]
            return

        if sql_upper.startswith(
            "INSERT INTO INTERESTS (USER_ID, TITLE, DESCRIPTION, TRIAGE_TERMS, STATUS) VALUES (%S, %S, %S, %S, 'ACTIVE') RETURNING ID, TITLE, DESCRIPTION, TRIAGE_TERMS, STATUS, CREATED_AT, UPDATED_AT"
        ):
            user_id, title, description, triage_terms = params
            interest = self._store.add_interest(
                user_id=user_id,
                title=title,
                description=description,
                triage_terms=list(triage_terms),
                status="active",
            )
            self._result = [_interest_row(interest)]
            return

        if sql_upper.startswith(
            "SELECT ID, TITLE, DESCRIPTION, TRIAGE_TERMS, STATUS, CREATED_AT, UPDATED_AT FROM INTERESTS WHERE ID = %S AND USER_ID = %S"
        ):
            interest_id, user_id = params
            interest = self._store.interests.get(interest_id)
            if interest and interest["user_id"] == user_id:
                self._result = [_interest_row(interest)]
            return

        if sql_upper.startswith(
            "UPDATE INTERESTS SET TITLE = %S, DESCRIPTION = %S, TRIAGE_TERMS = %S, UPDATED_AT = GREATEST(CLOCK_TIMESTAMP(), UPDATED_AT + INTERVAL '1 MICROSECOND') WHERE ID = %S AND USER_ID = %S RETURNING ID, TITLE, DESCRIPTION, TRIAGE_TERMS, STATUS, CREATED_AT, UPDATED_AT"
        ):
            title, description, triage_terms, interest_id, user_id = params
            interest = self._store.interests.get(interest_id)
            if interest and interest["user_id"] == user_id:
                interest["title"] = title
                interest["description"] = description
                interest["triage_terms"] = list(triage_terms)
                interest["updated_at"] = self._store._next_updated_at(interest["updated_at"])
                self._result = [_interest_row(interest)]
            return

        if sql_upper.startswith(
            "UPDATE INTERESTS SET STATUS = %S, UPDATED_AT = GREATEST(CLOCK_TIMESTAMP(), UPDATED_AT + INTERVAL '1 MICROSECOND') WHERE ID = %S AND USER_ID = %S AND STATUS = %S RETURNING ID, TITLE, DESCRIPTION, TRIAGE_TERMS, STATUS, CREATED_AT, UPDATED_AT"
        ):
            new_status, interest_id, user_id, expected_status = params
            interest = self._store.interests.get(interest_id)
            if interest and interest["user_id"] == user_id and interest["status"] == expected_status:
                interest["status"] = new_status
                interest["updated_at"] = self._store._next_updated_at(interest["updated_at"])
                self._result = [_interest_row(interest)]
            return

        if sql_upper.startswith("SELECT ID FROM INTERESTS WHERE ID = %S AND USER_ID = %S"):
            interest_id, user_id = params
            interest = self._store.interests.get(interest_id)
            if interest and interest["user_id"] == user_id:
                self._result = [(interest["id"],)]
            return

        if sql_upper.startswith("DELETE FROM INTERESTS WHERE ID = %S AND USER_ID = %S RETURNING ID"):
            interest_id, user_id = params
            interest = self._store.interests.get(interest_id)
            if interest and interest["user_id"] == user_id:
                del self._store.interests[interest_id]
                self._store.relevance_evaluations = [
                    ev
                    for ev in self._store.relevance_evaluations
                    if ev["interest_id"] != interest_id
                ]
                self._result = [(interest_id,)]
            return

        if sql_upper.startswith(
            "SELECT I.ID, I.USER_ID, I.TITLE, I.DESCRIPTION, I.TRIAGE_TERMS, I.UPDATED_AT FROM INTERESTS AS I JOIN USERS AS U ON U.ID = I.USER_ID WHERE I.STATUS = 'ACTIVE' AND U.STATUS = 'APPROVED' ORDER BY I.ID ASC"
        ):
            matching = []
            for interest in sorted(self._store.interests.values(), key=lambda i: i["id"]):
                if interest["status"] != "active":
                    continue
                user = self._store.by_id.get(interest["user_id"])
                if not user or user["status"] != "approved":
                    continue
                matching.append(
                    (
                        interest["id"],
                        interest["user_id"],
                        interest["title"],
                        interest["description"],
                        list(interest["triage_terms"]),
                        interest["updated_at"],
                    )
                )
            self._result = matching
            return

        if sql_upper.startswith(
            "SELECT RE.INTEREST_ID, RE.INTEREST_UPDATED_AT, RE.EDITAL_URL, RE.STAGE_1_PASSED, RE.DECISION, RE.JUSTIFICATION, RE.EVALUATED_AT FROM RELEVANCE_EVALUATIONS AS RE JOIN INTERESTS AS I ON I.ID = RE.INTEREST_ID AND I.UPDATED_AT = RE.INTEREST_UPDATED_AT JOIN USERS AS U ON U.ID = I.USER_ID WHERE I.STATUS = 'ACTIVE' AND U.STATUS = 'APPROVED' ORDER BY RE.ID ASC"
        ):
            matching_evals = []
            for ev in sorted(self._store.relevance_evaluations, key=lambda e: e["id"]):
                interest = self._store.interests.get(ev["interest_id"])
                if not interest or interest["status"] != "active":
                    continue
                user = self._store.by_id.get(interest["user_id"])
                if not user or user["status"] != "approved":
                    continue
                if _normalize_utc(ev["interest_updated_at"]) != _normalize_utc(interest["updated_at"]):
                    continue
                matching_evals.append(
                    (
                        ev["interest_id"],
                        ev["interest_updated_at"],
                        ev["edital_url"],
                        ev["stage_1_passed"],
                        ev["decision"],
                        ev["justification"],
                        ev["evaluated_at"],
                    )
                )
            self._result = matching_evals
            return

        if sql_upper.startswith(
            "INSERT INTO RELEVANCE_EVALUATIONS (EDITAL_URL, INTEREST_ID, INTEREST_UPDATED_AT, STAGE_1_PASSED, DECISION, JUSTIFICATION) VALUES (%S, %S, %S, %S, %S, %S) ON CONFLICT (EDITAL_URL, INTEREST_ID, INTEREST_UPDATED_AT) DO NOTHING RETURNING ID"
        ):
            (
                edital_url,
                interest_id,
                interest_updated_at,
                stage_1_passed,
                decision,
                justification,
            ) = params
            if decision not in ("approved", "rejected"):
                raise ValueError(f"Invalid decision: {decision}")
            norm_updated_at = _normalize_utc(interest_updated_at)
            duplicate = any(
                ev["edital_url"] == edital_url
                and ev["interest_id"] == interest_id
                and _normalize_utc(ev["interest_updated_at"]) == norm_updated_at
                for ev in self._store.relevance_evaluations
            )
            if duplicate:
                self._result = []
                return
            ev_row = self._store.add_relevance_evaluation(
                edital_url=edital_url,
                interest_id=interest_id,
                interest_updated_at=norm_updated_at,
                stage_1_passed=bool(stage_1_passed),
                decision=decision,
                justification=justification,
            )
            self._result = [(ev_row["id"],)]
            return

        if sql_upper.startswith(
            "SELECT I.ID, I.TITLE, I.DESCRIPTION, I.STATUS, I.UPDATED_AT, U.STATUS FROM INTERESTS AS I JOIN USERS AS U ON U.ID = I.USER_ID WHERE I.ID = ANY(%S)"
        ):
            interest_ids = set(params[0])
            matching_interests: list[tuple[Any, ...]] = []
            for interest in self._store.interests.values():
                if interest["id"] not in interest_ids:
                    continue
                user = self._store.by_id.get(interest["user_id"])
                if not user:
                    continue
                matching_interests.append(
                    (
                        interest["id"],
                        interest["title"],
                        interest["description"],
                        interest["status"],
                        interest["updated_at"],
                        user["status"],
                    )
                )
            self._result = matching_interests
            return

        if sql_upper.startswith(
            "SELECT INTEREST_ID, INTEREST_UPDATED_AT, DECISION, JUSTIFICATION FROM RELEVANCE_EVALUATIONS WHERE EDITAL_URL = %S AND INTEREST_ID = ANY(%S)"
        ):
            edital_url, interest_ids = params
            id_set = set(interest_ids)
            self._result = [
                (
                    ev["interest_id"],
                    ev["interest_updated_at"],
                    ev["decision"],
                    ev["justification"],
                )
                for ev in self._store.relevance_evaluations
                if ev["edital_url"] == edital_url and ev["interest_id"] in id_set
            ]
            return

        if sql_upper.startswith(
            "SELECT DECISION, JUSTIFICATION FROM RELEVANCE_EVALUATIONS WHERE EDITAL_URL = %S AND INTEREST_ID = %S AND INTEREST_UPDATED_AT = %S LIMIT 1"
        ):
            edital_url, interest_id, interest_updated_at = params
            norm_updated_at = _normalize_utc(interest_updated_at)
            for ev in self._store.relevance_evaluations:
                if (
                    ev["edital_url"] == edital_url
                    and ev["interest_id"] == interest_id
                    and _normalize_utc(ev["interest_updated_at"]) == norm_updated_at
                ):
                    self._result = [(ev["decision"], ev["justification"])]
                    return
            return

        if sql_upper.startswith("SELECT COUNT(*) FROM NOTIFICATIONS WHERE USER_ID = %S"):
            user_id = params[0]
            total = sum(
                1 for n in self._store.notifications if n["user_id"] == user_id
            )
            self._result = [(total,)]
            return

        if sql_upper.startswith("SELECT N.ID, N.EDITAL_URL, N.SENT_AT") and (
            "FROM NOTIFICATIONS" in sql_upper
        ):
            user_id, limit, offset = params
            rows: list[tuple[Any, ...]] = []
            for notification in self._store.notifications:
                if notification["user_id"] != user_id:
                    continue
                sent_at = _normalize_utc(notification["sent_at"])
                matched: list[dict[str, Any]] = []
                for interest in self._store.interests.values():
                    if interest["user_id"] != user_id:
                        continue
                    evaluations = [
                        ev
                        for ev in self._store.relevance_evaluations
                        if ev["edital_url"] == notification["edital_url"]
                        and ev["interest_id"] == interest["id"]
                        and ev["decision"] == "approved"
                    ]
                    if not evaluations:
                        continue
                    before_send = [
                        ev
                        for ev in evaluations
                        if _normalize_utc(ev["evaluated_at"]) <= sent_at
                    ]
                    candidates = before_send or evaluations
                    chosen = max(
                        candidates,
                        key=lambda ev: (_normalize_utc(ev["evaluated_at"]), ev["id"]),
                    )
                    matched.append(
                        {
                            "interest_id": interest["id"],
                            "title": interest["title"],
                            "status": interest["status"],
                            "justification": chosen["justification"],
                        }
                    )
                matched.sort(key=lambda item: (item["title"], item["interest_id"]))
                rows.append(
                    (
                        notification["id"],
                        notification["edital_url"],
                        notification["sent_at"],
                        matched,
                    )
                )
            rows.sort(
                key=lambda row: (_normalize_utc(row[2]), row[0]),
                reverse=True,
            )
            self._result = rows[offset : offset + limit]
            return

        if sql_upper.startswith(
            "INSERT INTO NOTIFICATIONS (USER_ID, EDITAL_URL) VALUES (%S, %S) ON CONFLICT (USER_ID, EDITAL_URL) DO NOTHING RETURNING ID"
        ):
            user_id, edital_url = params
            duplicate = any(
                n["user_id"] == user_id and n["edital_url"] == edital_url
                for n in self._store.notifications
            )
            if duplicate:
                self._result = []
                return
            notif_row = self._store.add_notification(
                user_id=user_id,
                edital_url=edital_url,
            )
            self._result = [(notif_row["id"],)]
            return

        if sql_upper.startswith("DELETE FROM NOTIFICATIONS WHERE ID = %S"):
            notif_id = params[0]
            self._store.notifications = [
                n for n in self._store.notifications if n["id"] != notif_id
            ]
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
        self._next_reset_token_id = 1
        self._next_interest_id = 1
        self._next_relevance_evaluation_id = 1
        self._next_notification_id = 1
        self.by_id: dict[int, dict[str, Any]] = {}
        self.by_email: dict[str, dict[str, Any]] = {}
        self.password_reset_tokens: list[dict[str, Any]] = []
        self.interests: dict[int, dict[str, Any]] = {}
        self.relevance_evaluations: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []

    def _next_updated_at(self, previous: datetime) -> datetime:
        now = datetime.now(timezone.utc)
        if now <= previous:
            return previous + timedelta(microseconds=1)
        return now

    def add_interest(
        self,
        *,
        user_id: int,
        title: str,
        description: str,
        triage_terms: list[str] | None = None,
        status: str = "active",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        interest = {
            "id": self._next_interest_id,
            "user_id": user_id,
            "title": title,
            "description": description,
            "triage_terms": list(triage_terms or []),
            "status": status,
            "created_at": now,
            "updated_at": now,
        }
        self._next_interest_id += 1
        self.interests[interest["id"]] = interest
        return interest

    def add_relevance_evaluation(
        self,
        *,
        edital_url: str,
        interest_id: int,
        interest_updated_at: datetime,
        stage_1_passed: bool,
        decision: str,
        justification: str = "",
        evaluated_at: datetime | None = None,
    ) -> dict[str, Any]:
        row = {
            "id": self._next_relevance_evaluation_id,
            "edital_url": edital_url,
            "interest_id": interest_id,
            "interest_updated_at": _normalize_utc(interest_updated_at),
            "stage_1_passed": bool(stage_1_passed),
            "decision": decision,
            "justification": justification,
            "evaluated_at": evaluated_at or datetime.now(timezone.utc),
        }
        self._next_relevance_evaluation_id += 1
        self.relevance_evaluations.append(row)
        return row

    def add_notification(
        self,
        *,
        user_id: int,
        edital_url: str,
        sent_at: datetime | None = None,
    ) -> dict[str, Any]:
        row = {
            "id": self._next_notification_id,
            "user_id": user_id,
            "edital_url": edital_url,
            "sent_at": sent_at or datetime.now(timezone.utc),
        }
        self._next_notification_id += 1
        self.notifications.append(row)
        return row

    def add_password_reset_token(
        self,
        *,
        user_id: int,
        token_hash: str,
        expires_at: datetime,
        created_at: datetime | None = None,
        used_at: datetime | None = None,
    ) -> dict[str, Any]:
        row = {
            "id": self._next_reset_token_id,
            "user_id": user_id,
            "token_hash": token_hash,
            "expires_at": expires_at,
            "used_at": used_at,
            "created_at": created_at or datetime.now(timezone.utc),
        }
        self._next_reset_token_id += 1
        self.password_reset_tokens.append(row)
        return row

    def add_user(
        self,
        email: str,
        password_hash: str,
        role: str = "user",
        status: str = "pending",
        token_version: int = 0,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        user = {
            "id": self._next_id,
            "email": email,
            "password_hash": password_hash,
            "role": role,
            "status": status,
            "token_version": token_version,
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
    monkeypatch.setenv("FRONTEND_URL", "https://painel.govoportunidades.test")
    monkeypatch.setenv("SCRAPY_MAIL_HOST", "smtp.test.local")
    monkeypatch.setenv("SCRAPY_MAIL_PORT", "587")
    monkeypatch.setenv("SCRAPY_MAIL_USER", "noreply@govoportunidades.test")
    monkeypatch.setenv("SCRAPY_MAIL_PASS", "smtp-secret-pass")
    monkeypatch.setenv("SCRAPY_MAIL_FROM", "noreply@govoportunidades.test")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter-api-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "deepseek/deepseek-chat-v3-0324:free")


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
