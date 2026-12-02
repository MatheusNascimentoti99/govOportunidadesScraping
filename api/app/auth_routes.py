"""
auth_routes.py – Endpoints de cadastro de Usuário e autenticação em cookie HttpOnly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status

from .auth import (
    AuthenticatedUser,
    PASSWORD_RESET_COOLDOWN_SECONDS,
    PASSWORD_RESET_TOKEN_TTL_SECONDS,
    clear_auth_cookie,
    create_access_token,
    generate_password_reset_token,
    get_current_user,
    hash_password,
    hash_password_reset_token,
    normalize_email,
    set_auth_cookie,
    verify_password,
)
from .email_service import (
    EmailDeliveryError,
    send_password_changed_email,
    send_password_reset_email,
)
from .models import get_db
from .schemas import (
    ErrorResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    ResetPasswordResponse,
    ResetPasswordValidateRequest,
    ResetPasswordValidateResponse,
    UserResponse,
)

auth_router = APIRouter(prefix="/api/auth", tags=["Autenticação"])

_BLOCKED_STATUS_MESSAGES: dict[str, str] = {
    "pending": "Seu cadastro está pendente de aprovação por um Admin.",
    "rejected": "Seu cadastro foi recusado por um Admin.",
    "disabled": "Seu acesso foi desativado por um Admin.",
}

_PASSWORD_RESET_ELIGIBLE_STATUSES = {"active", "pending"}
_FORGOT_PASSWORD_GENERIC_MESSAGE = (
    "Se este e-mail estiver cadastrado, enviaremos as instruções de recuperação de senha."
)
_INVALID_RESET_TOKEN_MESSAGE = (
    "Este link de redefinição de senha é inválido ou expirou. Solicite um novo link."
)


@auth_router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Cadastrar novo Usuário",
    description=(
        "Cria um novo Usuário com status `pending` e senha protegida por hash bcrypt. "
        "O acesso permanece bloqueado até aprovação por um Admin."
    ),
    responses={
        201: {"description": "Cadastro criado com status pendente.", "model": RegisterResponse},
        409: {"description": "E-mail já cadastrado.", "model": ErrorResponse},
        422: {"description": "Dados inválidos."},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def register_user(body: RegisterRequest, conn=Depends(get_db)):
    normalized_email = normalize_email(str(body.email))
    password_hash = hash_password(body.password)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (email, password_hash, role, status)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (email) DO NOTHING
            RETURNING id, email, role, status
            """,
            (normalized_email, password_hash, "user", "pending"),
        )
        row = cur.fetchone()
        conn.commit()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este e-mail já está cadastrado.",
        )

    user = AuthenticatedUser(id=row[0], email=row[1], role=row[2], status=row[3])
    return {
        **user.to_dict(),
        "message": "Cadastro realizado com sucesso! Seu acesso aguarda aprovação por um Admin.",
    }


@auth_router.post(
    "/login",
    response_model=UserResponse,
    summary="Autenticar Usuário",
    description=(
        "Valida e-mail, senha e status do Usuário. Usuários ativos recebem um JWT assinado "
        "em cookie HttpOnly; Usuários com status `pending`, `rejected` ou `disabled` recebem 403."
    ),
    responses={
        200: {"description": "Login realizado com sucesso.", "model": UserResponse},
        401: {"description": "Credenciais inválidas.", "model": ErrorResponse},
        403: {"description": "Usuário não está ativo (pendente, recusado ou desativado).", "model": ErrorResponse},
        503: {"description": "Serviço ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def login_user(body: LoginRequest, response: Response, conn=Depends(get_db)):
    normalized_email = normalize_email(str(body.email))

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, email, password_hash, role, status, token_version
            FROM users
            WHERE email = %s
            LIMIT 1
            """,
            (normalized_email,),
        )
        row = cur.fetchone()

    if not row or not verify_password(body.password, row[2]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha inválidos.",
        )

    user = AuthenticatedUser(id=row[0], email=row[1], role=row[3], status=row[4])
    if user.status != "active":
        detail = _BLOCKED_STATUS_MESSAGES.get(
            user.status,
            "Seu acesso não está habilitado no momento.",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )

    token_version = row[5] if row[5] is not None else 0
    token = create_access_token(
        user_id=user.id,
        email=user.email,
        role=user.role,
        token_version=token_version,
    )
    set_auth_cookie(response, token)
    return user.to_dict()


@auth_router.get(
    "/me",
    response_model=UserResponse,
    summary="Consultar Usuário autenticado",
    description="Retorna os dados do Usuário ativo autenticado pelo cookie HttpOnly.",
    responses={
        200: {"description": "Sessão ativa retornada com sucesso.", "model": UserResponse},
        401: {"description": "Não autenticado ou sessão inválida.", "model": ErrorResponse},
        503: {"description": "Serviço ou banco de dados indisponível.", "model": ErrorResponse},
    },
)
def get_me(current_user: AuthenticatedUser = Depends(get_current_user)):
    return current_user.to_dict()


@auth_router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Encerrar sessão do Usuário",
    description="Remove o cookie HttpOnly de autenticação.",
    responses={
        200: {"description": "Sessão encerrada com sucesso.", "model": LogoutResponse},
    },
)
def logout_user(response: Response):
    clear_auth_cookie(response)
    return {"message": "Sessão encerrada com sucesso."}


@auth_router.post(
    "/forgot-password",
    response_model=ForgotPasswordResponse,
    summary="Solicitar link de recuperação de senha por e-mail",
    description=(
        "Emite um link único válido por 1 hora para Usuários `active`, Usuários `pending` "
        "(mantendo o status pendente) e Admins. Retorna resposta genérica para evitar "
        "enumeração de e-mails e aplica cooldown de 60 segundos por Usuário no banco."
    ),
    responses={
        200: {
            "description": "Solicitação processada com resposta genérica.",
            "model": ForgotPasswordResponse,
        },
        422: {"description": "Formato de e-mail inválido."},
        503: {
            "description": "Serviço de e-mail ou banco de dados indisponível.",
            "model": ErrorResponse,
        },
    },
)
def forgot_password(body: ForgotPasswordRequest, conn=Depends(get_db)):
    normalized_email = normalize_email(str(body.email))

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, email, role, status
            FROM users
            WHERE email = %s
            LIMIT 1
            """,
            (normalized_email,),
        )
        row = cur.fetchone()

    if not row:
        return {"message": _FORGOT_PASSWORD_GENERIC_MESSAGE}

    user_id, user_email, _role, user_status = row
    if user_status not in _PASSWORD_RESET_ELIGIBLE_STATUSES:
        return {"message": _FORGOT_PASSWORD_GENERIC_MESSAGE}

    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT created_at
            FROM password_reset_tokens
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (user_id,),
        )
        latest_token = cur.fetchone()

    if latest_token and latest_token[0] is not None:
        last_created_at = latest_token[0]
        if last_created_at.tzinfo is None:
            last_created_at = last_created_at.replace(tzinfo=timezone.utc)
        if (now - last_created_at) < timedelta(seconds=PASSWORD_RESET_COOLDOWN_SECONDS):
            return {"message": _FORGOT_PASSWORD_GENERIC_MESSAGE}

    raw_token, token_hash = generate_password_reset_token()
    expires_at = now + timedelta(seconds=PASSWORD_RESET_TOKEN_TTL_SECONDS)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO password_reset_tokens (user_id, token_hash, expires_at, created_at)
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (user_id, token_hash, expires_at, now),
        )
        inserted = cur.fetchone()
        token_id = inserted[0]
        conn.commit()

    try:
        send_password_reset_email(user_email, raw_token)
    except EmailDeliveryError as exc:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM password_reset_tokens WHERE id = %s",
                (token_id,),
            )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível enviar o e-mail de recuperação no momento. Tente novamente em instantes.",
        ) from exc

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE password_reset_tokens
            SET used_at = %s
            WHERE user_id = %s AND id <> %s AND used_at IS NULL
            """,
            (now, user_id, token_id),
        )
        conn.commit()

    return {"message": _FORGOT_PASSWORD_GENERIC_MESSAGE}


@auth_router.post(
    "/reset-password/validate",
    response_model=ResetPasswordValidateResponse,
    summary="Validar token de redefinição de senha",
    description=(
        "Valida previamente via POST se o token de redefinição existe, não expirou, "
        "não foi utilizado e pertence a um Usuário elegível (`active` ou `pending`)."
    ),
    responses={
        200: {"description": "Token válido para redefinição.", "model": ResetPasswordValidateResponse},
        400: {"description": "Token ausente, inválido, expirado, usado ou Usuário bloqueado.", "model": ErrorResponse},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def validate_reset_password_token(body: ResetPasswordValidateRequest, conn=Depends(get_db)):
    raw_token = body.token.strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_INVALID_RESET_TOKEN_MESSAGE,
        )

    token_hash = hash_password_reset_token(raw_token)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT prt.id, prt.expires_at, prt.used_at, u.status
            FROM password_reset_tokens AS prt
            JOIN users AS u ON u.id = prt.user_id
            WHERE prt.token_hash = %s
            LIMIT 1
            """,
            (token_hash,),
        )
        row = cur.fetchone()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_INVALID_RESET_TOKEN_MESSAGE,
        )

    _token_id, expires_at, used_at, user_status = row
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)
    if used_at is not None or expires_at <= now or user_status not in _PASSWORD_RESET_ELIGIBLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_INVALID_RESET_TOKEN_MESSAGE,
        )

    return {"valid": True, "message": "Link de redefinição válido."}


@auth_router.post(
    "/reset-password",
    response_model=ResetPasswordResponse,
    summary="Concluir redefinição de senha",
    description=(
        "Consome atomicamente o token único de recuperação, atualiza a senha do Usuário "
        "(preservando status `pending` quando aplicável) e retorna confirmação sem login automático."
    ),
    responses={
        200: {"description": "Senha redefinida com sucesso.", "model": ResetPasswordResponse},
        400: {"description": "Token ausente, inválido, expirado, usado ou Usuário bloqueado.", "model": ErrorResponse},
        422: {"description": "Nova senha inválida ou confirmação divergente."},
        503: {"description": "Banco de dados indisponível.", "model": ErrorResponse},
    },
)
def reset_password(body: ResetPasswordRequest, conn=Depends(get_db)):
    raw_token = body.token.strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_INVALID_RESET_TOKEN_MESSAGE,
        )

    token_hash = hash_password_reset_token(raw_token)
    new_password_hash = hash_password(body.password)
    now = datetime.now(timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE password_reset_tokens AS prt
            SET used_at = %s
            FROM users AS u
            WHERE prt.user_id = u.id
              AND prt.token_hash = %s
              AND prt.used_at IS NULL
              AND prt.expires_at > %s
              AND u.status IN ('active', 'pending')
            RETURNING prt.user_id, u.email
            """,
            (now, token_hash, now),
        )
        consumed = cur.fetchone()
        if not consumed:
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=_INVALID_RESET_TOKEN_MESSAGE,
            )

        user_id, user_email = consumed
        cur.execute(
            """
            UPDATE users
            SET password_hash = %s,
                token_version = token_version + 1,
                updated_at = NOW()
            WHERE id = %s AND status IN ('active', 'pending')
            RETURNING id
            """,
            (new_password_hash, user_id),
        )
        updated_user = cur.fetchone()
        if not updated_user:
            conn.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=_INVALID_RESET_TOKEN_MESSAGE,
            )
        conn.commit()

    send_password_changed_email(user_email)
    return {"message": "Senha redefinida com sucesso. Faça login com sua nova senha."}
