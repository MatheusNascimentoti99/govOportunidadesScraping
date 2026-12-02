"""
schemas.py – Schemas Pydantic para request/response da API com documentação OpenAPI.
"""
from datetime import datetime, timezone
from typing import List, Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


UserRole = Literal["user", "admin"]
UserStatus = Literal["pending", "approved", "rejected"]
InterestStatus = Literal["active", "paused"]
RelevanceDecision = Literal["approved", "rejected"]


# ─────────────────────────────────────────────────────────────────────────────
# Autenticação e Cadastro de Usuário
# ─────────────────────────────────────────────────────────────────────────────

class _PasswordConfirmationBase(BaseModel):
    """Base compartilhada para payloads com senha (8 a 72 bytes UTF-8) e confirmação."""
    password: str = Field(
        ...,
        min_length=1,
        max_length=72,
        description="Senha de acesso (entre 8 e 72 bytes UTF-8).",
        examples=["senha-segura-123"],
    )
    password_confirmation: str = Field(
        ...,
        min_length=1,
        description="Confirmação da senha de acesso.",
        examples=["senha-segura-123"],
    )

    @field_validator("password")
    @classmethod
    def password_within_utf8_byte_range(cls, v: str) -> str:
        byte_len = len(v.encode("utf-8"))
        if byte_len < 8 or byte_len > 72:
            raise ValueError("A senha deve ter entre 8 e 72 bytes UTF-8.")
        return v

    @model_validator(mode="after")
    def passwords_must_match(self) -> "_PasswordConfirmationBase":
        if self.password != self.password_confirmation:
            raise ValueError("As senhas não coincidem.")
        return self


class RegisterRequest(_PasswordConfirmationBase):
    """Schema para solicitação de cadastro de novo Usuário."""
    email: EmailStr = Field(
        ...,
        description="Endereço de e-mail do Usuário.",
        examples=["usuario@exemplo.com"],
    )


class UserResponse(BaseModel):
    """Representação pública de um Usuário autenticado."""
    id: int = Field(..., examples=[1])
    email: EmailStr = Field(..., examples=["usuario@exemplo.com"])
    role: UserRole = Field(..., examples=["user"])
    status: UserStatus = Field(..., examples=["approved"])


class RegisterResponse(UserResponse):
    """Resposta após cadastro de novo Usuário com status pendente."""
    message: str = Field(
        ...,
        description="Mensagem orientando que o acesso aguarda aprovação por um Admin.",
        examples=["Cadastro realizado com sucesso! Seu acesso aguarda aprovação por um Admin."],
    )


class LoginRequest(BaseModel):
    """Schema para autenticação de Usuário com e-mail e senha."""
    email: EmailStr = Field(
        ...,
        description="Endereço de e-mail do Usuário.",
        examples=["usuario@exemplo.com"],
    )
    password: str = Field(
        ...,
        min_length=1,
        description="Senha cadastrada pelo Usuário.",
        examples=["senha-segura-123"],
    )


class LogoutResponse(BaseModel):
    """Confirmação de encerramento da sessão autenticada."""
    message: str = Field(
        ...,
        description="Mensagem confirmando o encerramento da sessão.",
        examples=["Sessão encerrada com sucesso."],
    )


class ForgotPasswordRequest(BaseModel):
    """Schema para solicitação de link de recuperação de senha por e-mail."""
    email: EmailStr = Field(
        ...,
        description="Endereço de e-mail do Usuário para envio do link de recuperação.",
        examples=["usuario@exemplo.com"],
    )


class ForgotPasswordResponse(BaseModel):
    """Resposta genérica após solicitação de recuperação de senha."""
    message: str = Field(
        ...,
        description="Mensagem genérica de confirmação para evitar enumeração de e-mails.",
        examples=[
            "Se este e-mail estiver cadastrado, enviaremos as instruções de recuperação de senha."
        ],
    )


class ResetPasswordValidateRequest(BaseModel):
    """Schema para validação prévia de token de redefinição de senha via POST."""
    token: str = Field(
        default="",
        description="Token único recebido no link de recuperação de senha.",
        examples=["token-secreto-url-safe"],
    )


class ResetPasswordValidateResponse(BaseModel):
    """Confirmação de que o token de redefinição está apto para uso."""
    valid: bool = Field(..., examples=[True])
    message: str = Field(
        ...,
        description="Mensagem confirmando que o link de redefinição é válido.",
        examples=["Link de redefinição válido."],
    )


class ResetPasswordRequest(_PasswordConfirmationBase):
    """Schema para conclusão da redefinição de senha com token único."""
    token: str = Field(
        default="",
        description="Token único recebido no link de recuperação de senha.",
        examples=["token-secreto-url-safe"],
    )


class ResetPasswordResponse(BaseModel):
    """Confirmação de conclusão da redefinição de senha."""
    message: str = Field(
        ...,
        description="Mensagem confirmando que a senha foi redefinida.",
        examples=["Senha redefinida com sucesso. Faça login com sua nova senha."],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Administração de Usuários
# ─────────────────────────────────────────────────────────────────────────────

class AdminUserItem(UserResponse):
    """Representação detalhada de um Usuário no painel do Admin."""
    created_at: datetime = Field(
        ...,
        description="Data e hora de criação do cadastro em ISO 8601 UTC.",
    )
    updated_at: datetime = Field(
        ...,
        description="Data e hora da última atualização do cadastro em ISO 8601 UTC.",
    )


class AdminUsersListResponse(BaseModel):
    """Lista completa de Usuários cadastrados para gestão pelo Admin."""
    users: List[AdminUserItem] = Field(
        ...,
        description="Usuários cadastrados em todos os status.",
    )
    total: int = Field(
        ...,
        description="Total de Usuários cadastrados.",
        examples=[1],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Gestão de Interesses do Usuário
# ─────────────────────────────────────────────────────────────────────────────

MAX_TRIAGE_TERMS = 50
MAX_TRIAGE_TERM_LENGTH = 100


class _InterestPayloadBase(BaseModel):
    """Base compartilhada para criação e edição de um Interesse."""
    title: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Título curto do Interesse.",
        examples=["Inteligência Artificial no Setor Público"],
    )
    description: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="Descrição em linguagem natural do critério de relevância.",
        examples=["Editais para projetos de ciência de dados e IA aplicada à gestão pública."],
    )
    triage_terms: List[str] = Field(
        default_factory=list,
        description=(
            "Lista opcional de termos de triagem informados pelo Usuário. "
            "Quando omitida ou vazia, os termos são gerados automaticamente ao salvar."
        ),
        examples=[["inteligência artificial", "machine learning"]],
    )

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("O título do Interesse é obrigatório.")
        return trimmed

    @field_validator("description")
    @classmethod
    def description_must_not_be_blank(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("A descrição do Interesse é obrigatória.")
        return trimmed

    @field_validator("triage_terms", mode="before")
    @classmethod
    def coerce_none_triage_terms(cls, value: object) -> object:
        if value is None:
            return []
        return value

    @field_validator("triage_terms")
    @classmethod
    def normalize_triage_terms(cls, values: List[str]) -> List[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in values:
            term = raw.strip()
            if not term:
                continue
            if len(term) > MAX_TRIAGE_TERM_LENGTH:
                raise ValueError(
                    f"Cada termo de triagem deve ter no máximo {MAX_TRIAGE_TERM_LENGTH} caracteres."
                )
            key = term.casefold()
            if key in seen:
                continue
            seen.add(key)
            normalized.append(term)
        if len(normalized) > MAX_TRIAGE_TERMS:
            raise ValueError(
                f"Informe no máximo {MAX_TRIAGE_TERMS} termos de triagem."
            )
        return normalized


class InterestCreateRequest(_InterestPayloadBase):
    """Schema para criação de novo Interesse do Usuário."""


class InterestUpdateRequest(_InterestPayloadBase):
    """Schema para edição de um Interesse existente do Usuário."""


class InterestItem(BaseModel):
    """Representação pública de um Interesse do Usuário."""
    id: int = Field(..., examples=[1])
    title: str = Field(..., examples=["Inteligência Artificial no Setor Público"])
    description: str = Field(
        ...,
        examples=["Editais para projetos de ciência de dados e IA aplicada à gestão pública."],
    )
    triage_terms: List[str] = Field(
        ...,
        examples=[["inteligência artificial", "machine learning"]],
    )
    status: InterestStatus = Field(..., examples=["active"])
    created_at: datetime = Field(
        ...,
        description="Data e hora de criação do Interesse em ISO 8601 UTC.",
    )
    updated_at: datetime = Field(
        ...,
        description="Data e hora da última alteração do Interesse em ISO 8601 UTC.",
    )


class InterestsListResponse(BaseModel):
    """Lista de Interesses pertencentes ao Usuário autenticado."""
    interests: List[InterestItem] = Field(
        ...,
        description="Interesses cadastrados pelo Usuário autenticado.",
    )
    total: int = Field(
        ...,
        description="Total de Interesses do Usuário autenticado.",
        examples=[1],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Avaliação de Relevância (Crawler Interno)
# ─────────────────────────────────────────────────────────────────────────────

class ExistingRelevanceEvaluationItem(BaseModel):
    """Avaliação de Relevância já persistida para a versão atual de um Interesse."""
    edital_url: str = Field(
        ...,
        description="URL completa do Edital já avaliado.",
        examples=["https://oportunidades.sigepe.gov.br/oportunidades/exemplo/123"],
    )
    stage_1_passed: bool = Field(
        ...,
        description="Indica se o Edital passou pela Etapa 1 (triagem rápida por termos).",
        examples=[True],
    )
    decision: RelevanceDecision = Field(
        ...,
        description="Decisão final da Avaliação de Relevância ('approved' ou 'rejected').",
        examples=["approved"],
    )
    justification: str = Field(
        ...,
        description="Justificativa textual da decisão da Avaliação de Relevância.",
        examples=["O Edital trata diretamente de projetos de IA aplicados ao setor público."],
    )
    evaluated_at: datetime = Field(
        ...,
        description="Data e hora em que a Avaliação de Relevância foi persistida em ISO 8601 UTC.",
    )


class ActiveInterestForCrawler(BaseModel):
    """Interesse ativo de Usuário aprovado retornado para o crawler Scrapy."""
    id: int = Field(..., examples=[1])
    user_id: int = Field(..., examples=[10])
    title: str = Field(..., examples=["Inteligência Artificial no Setor Público"])
    description: str = Field(
        ...,
        examples=["Editais para projetos de ciência de dados e IA aplicada à gestão pública."],
    )
    triage_terms: List[str] = Field(
        ...,
        examples=[["inteligência artificial", "machine learning"]],
    )
    updated_at: datetime = Field(
        ...,
        description="Versão atual do Interesse (timestamp da última alteração em ISO 8601 UTC).",
    )
    evaluations: List[ExistingRelevanceEvaluationItem] = Field(
        default_factory=list,
        description="Avaliações de Relevância já persistidas para a versão atual (`updated_at`) deste Interesse.",
    )


class ActiveInterestsResponse(BaseModel):
    """Lista de Interesses ativos de Usuários aprovados com suas avaliações vigentes."""
    interests: List[ActiveInterestForCrawler] = Field(
        ...,
        description="Interesses ativos pertencentes a Usuários com status aprovado.",
    )
    total: int = Field(
        ...,
        description="Total de Interesses ativos retornados.",
        examples=[1],
    )


class RelevanceEvaluationCreateItem(BaseModel):
    """Item de Avaliação de Relevância enviado pelo crawler para persistência."""
    edital_url: str = Field(
        ...,
        min_length=1,
        description="URL completa do Edital avaliado.",
        examples=["https://oportunidades.sigepe.gov.br/oportunidades/exemplo/123"],
    )
    interest_id: int = Field(
        ...,
        ge=1,
        description="Identificador do Interesse avaliado.",
        examples=[1],
    )
    interest_updated_at: datetime = Field(
        ...,
        description="Timestamp `updated_at` da versão do Interesse utilizada na avaliação.",
    )
    stage_1_passed: bool = Field(
        ...,
        description="Indica se o Edital passou pela Etapa 1 (triagem rápida por termos).",
        examples=[True],
    )
    decision: RelevanceDecision = Field(
        ...,
        description="Decisão da Avaliação de Relevância ('approved' ou 'rejected').",
        examples=["approved"],
    )
    justification: str = Field(
        default="",
        description="Justificativa textual da Avaliação de Relevância.",
        examples=["O Edital contempla contratação de especialistas em ciência de dados."],
    )

    @field_validator("edital_url")
    @classmethod
    def edital_url_must_not_be_blank(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("A URL do Edital é obrigatória.")
        return trimmed

    @field_validator("interest_updated_at")
    @classmethod
    def normalize_interest_updated_at_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class RelevanceEvaluationBatchRequest(BaseModel):
    """Lote de Avaliações de Relevância enviado pelo crawler Scrapy."""
    evaluations: List[RelevanceEvaluationCreateItem] = Field(
        ...,
        description="Lista de Avaliações de Relevância concluídas para persistência.",
    )


class RelevanceEvaluationBatchResponse(BaseModel):
    """Resumo da persistência em lote de Avaliações de Relevância."""
    saved: int = Field(
        ...,
        description="Quantidade de novas Avaliações de Relevância persistidas.",
        examples=[2],
    )
    skipped: int = Field(
        ...,
        description="Quantidade de Avaliações ignoradas por já existirem para a mesma versão do Interesse.",
        examples=[0],
    )
    total: int = Field(
        ...,
        description="Total de Avaliações recebidas no lote.",
        examples=[2],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Notificações e Crawler (Interno)
# ─────────────────────────────────────────────────────────────────────────────

class SubscriberItem(BaseModel):
    """Representação de um assinante ativo e seus termos de interesse."""
    email: EmailStr = Field(
        ...,
        description="E-mail do assinante ativo.",
        examples=["usuario@exemplo.com"],
    )
    keywords: List[str] = Field(
        ...,
        description="Lista de palavras-chave normalizadas em letras minúsculas cadastradas pelo assinante.",
        examples=[["engenharia", "civil", "ti"]],
    )


class SubscribersListResponse(BaseModel):
    """Lista de assinantes ativos para uso pelo pipeline do Scrapy."""
    subscribers: List[SubscriberItem] = Field(
        ...,
        description="Lista de assinantes ativos cadastrados no banco de dados.",
    )
    total: int = Field(
        ...,
        description="Total de assinantes ativos encontrados.",
        examples=[1],
    )


class NotificationSendRequest(BaseModel):
    """Payload enviado pelo Scrapy para notificar um assinante sobre um edital correspondente."""
    edital_url: str = Field(
        ...,
        description="URL completa do edital no portal do governo.",
        examples=["https://oportunidades.sigepe.gov.br/oportunidades/exemplo/123"],
    )
    subscriber_email: EmailStr = Field(
        ...,
        description="E-mail do assinante destinatário.",
        examples=["usuario@exemplo.com"],
    )
    matched_keywords: List[str] = Field(
        default_factory=list,
        description="Lista de palavras-chave que casaram com o conteúdo do edital.",
        examples=[["engenharia", "civil"]],
    )
    summary: str = Field(
        default="",
        description="Resumo executivo do edital gerado via IA (OpenRouter).",
        examples=["Edital de seleção para contratação temporária de engenheiro civil..."],
    )
    text: str = Field(
        default="",
        description="Texto bruto extraído do PDF ou página do edital.",
        examples=["Ministério da Gestão e Inovação em Serviços Públicos..."],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "edital_url": "https://oportunidades.sigepe.gov.br/oportunidades/exemplo/123",
                "subscriber_email": "usuario@exemplo.com",
                "matched_keywords": ["engenharia", "civil"],
                "summary": "Edital para seleção de consultores em obras públicas...",
                "text": "Extrato de edital publicado no Diário Oficial...",
            }
        }
    )


class NotificationSendResponse(BaseModel):
    """Status do enfileiramento ou descarte da notificação."""
    status: str = Field(
        ...,
        description="Status do processamento da notificação ('queued', 'already_sent', 'ignored').",
        examples=["queued"],
    )
    message: str = Field(
        ...,
        description="Descrição detalhada sobre a ação tomada.",
        examples=["Notificação enfileirada para envio assíncrono."],
    )


class DedupCheckRequest(BaseModel):
    """Payload para checagem de deduplicação de envio."""
    edital_url: str = Field(
        ...,
        description="URL do edital para verificação de histórico.",
        examples=["https://oportunidades.sigepe.gov.br/oportunidades/exemplo/123"],
    )
    subscriber_email: str = Field(
        ...,
        description="E-mail do assinante.",
        examples=["usuario@exemplo.com"],
    )


class DedupCheckResponse(BaseModel):
    """Resultado da checagem de deduplicação."""
    already_sent: bool = Field(
        ...,
        description="`true` se este edital já foi enviado anteriormente para o assinante informado; `false` caso contrário.",
        examples=[False],
    )


class NotificationLogRequest(BaseModel):
    """Payload para registro manual de log de notificação enviada."""
    edital_url: str = Field(
        ...,
        description="URL do edital notificado.",
        examples=["https://oportunidades.sigepe.gov.br/oportunidades/exemplo/123"],
    )
    subscriber_email: str = Field(
        ...,
        description="E-mail do assinante notificado.",
        examples=["usuario@exemplo.com"],
    )


class NotificationLogResponse(BaseModel):
    """Confirmação de registro do log de envio."""
    message: str = Field(
        ...,
        description="Mensagem de sucesso do registro de envio.",
        examples=["Notificação registrada com sucesso."],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Sistema / Health
# ─────────────────────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    """Status operacional do serviço da API."""
    status: str = Field(
        ...,
        description="Status de disponibilidade da API.",
        examples=["ok"],
    )
    timestamp: str = Field(
        ...,
        description="Data e hora da checagem em formato ISO 8601 UTC.",
        examples=["2026-08-14T01:00:00.000000+00:00"],
    )


class ErrorResponse(BaseModel):
    """Modelo padrão para erros HTTP."""
    detail: str = Field(
        ...,
        description="Descrição detalhada do motivo do erro retornado pelo servidor.",
        examples=["API Key inválida."],
    )

