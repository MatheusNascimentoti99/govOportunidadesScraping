"""
settings.py – Configurações carregadas das variáveis de ambiente.
"""
from dataclasses import dataclass
import os

from dotenv import load_dotenv

load_dotenv()

# ── Banco de Dados ─────────────────────────────────────────────────
DATABASE_URL: str = os.getenv("DATABASE_URL", "")

# ── Segurança ──────────────────────────────────────────────────────
API_SECRET_KEY: str = os.getenv("API_SECRET_KEY", "")
AUTH_COOKIE_NAME: str = "access_token"
JWT_ALGORITHM: str = "HS256"


def get_api_secret_key() -> str:
    return os.getenv("API_SECRET_KEY", "")


def get_cron_secret() -> str:
    return os.getenv("CRON_SECRET", "").strip()


def get_jwt_secret_key() -> str:
    return os.getenv("JWT_SECRET_KEY", "").strip()


def get_jwt_expire_hours() -> int:
    return int(os.getenv("JWT_EXPIRE_HOURS", "168"))


def get_admin_email() -> str:
    return os.getenv("ADMIN_EMAIL", "").strip().lower()


def get_admin_password() -> str:
    return os.getenv("ADMIN_PASSWORD", "")


def get_frontend_url() -> str:
    return os.getenv("FRONTEND_URL", "http://localhost:3000").strip().rstrip("/")


def is_cookie_secure() -> bool:
    raw = os.getenv("COOKIE_SECURE", "").strip().lower()
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no"}:
        return False
    return bool(os.getenv("VERCEL"))

# ── SMTP ───────────────────────────────────────────────────────────
SMTP_HOST: str = os.getenv("SCRAPY_MAIL_HOST", "smtp.gmail.com")
SMTP_PORT: int = int(os.getenv("SCRAPY_MAIL_PORT", "587"))
SMTP_USER: str = os.getenv("SCRAPY_MAIL_USER", "")
SMTP_PASS: str = os.getenv("SCRAPY_MAIL_PASS", "")
SMTP_FROM: str = os.getenv("SCRAPY_MAIL_FROM", os.getenv("SCRAPY_MAIL_USER", ""))


@dataclass(frozen=True)
class SmtpConfig:
    """Configuração de conexão e autenticação SMTP."""
    host: str
    port: int
    user: str
    password: str
    sender: str

    @property
    def is_configured(self) -> bool:
        return bool(self.user and self.password)


def get_smtp_config() -> SmtpConfig:
    user = os.getenv("SCRAPY_MAIL_USER", "").strip()
    sender = os.getenv("SCRAPY_MAIL_FROM", user).strip() or user
    return SmtpConfig(
        host=os.getenv("SCRAPY_MAIL_HOST", "smtp.gmail.com").strip(),
        port=int(os.getenv("SCRAPY_MAIL_PORT", "587")),
        user=user,
        password=os.getenv("SCRAPY_MAIL_PASS", ""),
        sender=sender,
    )

# ── App ────────────────────────────────────────────────────────────
APP_BASE_URL: str = os.getenv("API_BASE_URL", "http://localhost:8000")

# ── OpenRouter (Resumo com LLM e Termos de Triagem) ────────────────
# A URL base é configurável para permitir qualquer endpoint compatível com
# OpenAI (proxy, gateway ou provedor alternativo).
DEFAULT_OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL: str = "deepseek/deepseek-chat-v3-0324:free"
OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL).strip() or DEFAULT_OPENROUTER_MODEL
OPENROUTER_MAX_TEXT_LENGTH: int = int(os.getenv("OPENROUTER_MAX_TEXT_LENGTH", "4000"))


def get_openrouter_base_url() -> str:
    raw = os.getenv("OPENROUTER_BASE_URL", "").strip()
    return (raw or DEFAULT_OPENROUTER_BASE_URL).rstrip("/")


def get_openrouter_api_key() -> str:
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def get_openrouter_model() -> str:
    return os.getenv("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL).strip() or DEFAULT_OPENROUTER_MODEL


def get_openrouter_max_text_length() -> int:
    raw = os.getenv("OPENROUTER_MAX_TEXT_LENGTH", "4000").strip()
    return max(1, int(raw)) if raw else 4000

