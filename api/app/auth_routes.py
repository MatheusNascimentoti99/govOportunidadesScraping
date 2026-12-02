"""
auth_routes.py – Endpoints de cadastro de Usuário e autenticação em cookie HttpOnly.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from .auth import (
    AuthenticatedUser,
    clear_auth_cookie,
    create_access_token,
    get_current_user,
    hash_password,
    normalize_email,
    set_auth_cookie,
    verify_password,
)
from .models import get_db
from .schemas import (
    ErrorResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
    RegisterResponse,
    UserResponse,
)

auth_router = APIRouter(prefix="/api/auth", tags=["Autenticação"])

_BLOCKED_STATUS_MESSAGES: dict[str, str] = {
    "pending": "Seu cadastro está pendente de aprovação por um Admin.",
    "rejected": "Seu cadastro foi recusado por um Admin.",
    "disabled": "Seu acesso foi desativado por um Admin.",
}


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
            SELECT id, email, password_hash, role, status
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

    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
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
