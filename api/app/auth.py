"""
auth.py – Helpers de hash de senha (bcrypt), autenticação JWT em cookie HttpOnly e bootstrap do Admin.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import secrets
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status

from .models import get_db
from .schemas import UserRole, UserStatus
from .settings import (
    AUTH_COOKIE_NAME,
    JWT_ALGORITHM,
    get_admin_email,
    get_admin_password,
    get_jwt_expire_hours,
    get_jwt_secret_key,
    is_cookie_secure,
)

logger = logging.getLogger("uvicorn.error")

BCRYPT_MAX_PASSWORD_BYTES = 72
PASSWORD_RESET_TOKEN_TTL_SECONDS = 3600
PASSWORD_RESET_COOLDOWN_SECONDS = 60


@dataclass(frozen=True)
class AuthenticatedUser:
    """Representação tipada de um Usuário carregado do banco."""
    id: int
    email: str
    role: UserRole
    status: UserStatus

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "role": self.role,
            "status": self.status,
        }


def normalize_email(email: str) -> str:
    """Normaliza endereço de e-mail para comparação e persistência consistentes."""
    return email.strip().lower()


def hash_password(password: str) -> str:
    """Gera hash seguro de senha utilizando bcrypt."""
    encoded = password.encode("utf-8")
    if len(encoded) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError(f"A senha excede o limite de {BCRYPT_MAX_PASSWORD_BYTES} bytes do bcrypt.")
    hashed = bcrypt.hashpw(encoded, bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Compara senha em texto plano com o hash bcrypt armazenado."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except ValueError:
        return False


def hash_password_reset_token(token: str) -> str:
    """Calcula o hash SHA-256 hexadecimal de um token de recuperação de senha."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_password_reset_token() -> tuple[str, str]:
    """Gera um token criptográfico URL-safe de uso único e seu hash SHA-256."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_password_reset_token(raw_token)


def _require_jwt_secret() -> str:
    secret = get_jwt_secret_key()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT_SECRET_KEY não configurada no servidor.",
        )
    return secret


def create_access_token(
    user_id: int,
    email: str,
    role: str,
    token_version: int = 0,
) -> str:
    """Emite um JWT assinado contendo a identidade e a versão de sessão do Usuário."""
    secret = _require_jwt_secret()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=get_jwt_expire_hours())
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "tv": token_version,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def set_auth_cookie(response: Response, token: str) -> None:
    """Grava o JWT em cookie HttpOnly no mesmo domínio."""
    max_age = get_jwt_expire_hours() * 3600
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(),
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    """Remove o cookie HttpOnly de autenticação."""
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=is_cookie_secure(),
        path="/",
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Valida a assinatura e expiração do JWT e retorna seu payload."""
    secret = _require_jwt_secret()
    try:
        payload = jwt.decode(token, secret, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida ou expirada.",
        ) from exc

    if not isinstance(payload, dict) or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida.",
        )
    return payload


def get_current_user(request: Request, conn=Depends(get_db)) -> AuthenticatedUser:
    """Resolve o Usuário aprovado a partir do cookie HttpOnly JWT."""
    token = request.cookies.get(AUTH_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticação necessária.",
        )

    payload = decode_access_token(token)
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida.",
        ) from exc

    raw_token_version = payload.get("tv", 0)
    if (
        isinstance(raw_token_version, bool)
        or not isinstance(raw_token_version, int)
        or raw_token_version < 0
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida.",
        )

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, email, role, status, token_version
            FROM users
            WHERE id = %s
            LIMIT 1
            """,
            (user_id,),
        )
        row = cur.fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida ou Usuário sem acesso aprovado.",
        )

    user = AuthenticatedUser(id=row[0], email=row[1], role=row[2], status=row[3])
    current_token_version = row[4] if row[4] is not None else 0
    if user.status != "approved" or raw_token_version != current_token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão inválida ou Usuário sem acesso aprovado.",
        )

    return user


def require_admin(current_user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    """Exige que o Usuário autenticado possua perfil Admin."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito a Admin.",
        )
    return current_user


def bootstrap_initial_admin(conn) -> bool:
    """Provisiona o Admin inicial a partir de ADMIN_EMAIL e ADMIN_PASSWORD de forma idempotente."""
    admin_email = normalize_email(get_admin_email())
    admin_password = get_admin_password()
    if not admin_email or not admin_password:
        return False

    if len(admin_password.encode("utf-8")) > BCRYPT_MAX_PASSWORD_BYTES:
        logger.error(
            "ADMIN_PASSWORD excede o limite de %d bytes do bcrypt; Admin inicial não provisionado.",
            BCRYPT_MAX_PASSWORD_BYTES,
        )
        return False

    with conn.cursor() as cur:
        cur.execute(
            "SELECT role, status FROM users WHERE email = %s LIMIT 1",
            (admin_email,),
        )
        existing = cur.fetchone()
        if existing is not None:
            existing_role, existing_status = existing
            if existing_role != "admin" or existing_status != "approved":
                logger.warning(
                    "E-mail de ADMIN_EMAIL (%s) já existe com role=%s e status=%s; "
                    "bootstrap ignorado para evitar sobrescrita silenciosa.",
                    admin_email,
                    existing_role,
                    existing_status,
                )
            return False

        password_hash = hash_password(admin_password)
        cur.execute(
            """
            INSERT INTO users (email, password_hash, role, status)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (email) DO NOTHING
            """,
            (admin_email, password_hash, "admin", "approved"),
        )
        conn.commit()
    logger.info("Admin inicial provisionado para %s.", admin_email)
    return True
