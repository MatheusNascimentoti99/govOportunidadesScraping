"""
email_service.py – Envio de e-mails transacionais via SMTP (decisão de cadastro e recuperação de senha).
"""
from __future__ import annotations

import logging
import smtplib
from email.mime.text import MIMEText
from typing import Literal
from urllib.parse import quote

from .settings import get_frontend_url, get_smtp_config

logger = logging.getLogger("uvicorn.error")

RegistrationDecision = Literal["approved", "rejected"]


class EmailDeliveryError(RuntimeError):
    """Erro levantado quando o envio de um e-mail transacional obrigatório falha."""


def send_registration_decision_email(email: str, decision: RegistrationDecision) -> None:
    """Envia e-mail SMTP comunicando aprovação ou recusa do cadastro de um Usuário."""
    smtp = get_smtp_config()
    if not smtp.is_configured:
        logger.warning(
            "Credenciais SMTP não configuradas. E-mail de decisão (%s) não enviado para %s.",
            decision,
            email,
        )
        return

    if decision == "approved":
        panel_url = f"{get_frontend_url()}/login"
        subject = "Seu cadastro no GovOportunidades foi aprovado"
        body = (
            "Olá!\n\n"
            "Seu cadastro no GovOportunidades foi aprovado por um Admin.\n"
            "Você já pode acessar o painel web para gerenciar seus Interesses e acompanhar "
            "Editais relevantes:\n\n"
            f"{panel_url}\n\n"
            "Equipe GovOportunidades"
        )
    else:
        subject = "Atualização sobre seu cadastro no GovOportunidades"
        body = (
            "Olá!\n\n"
            "Informamos que sua solicitação de cadastro no GovOportunidades foi recusada "
            "por um Admin.\n\n"
            "Caso considere que houve algum engano, entre em contato com a administração "
            "do sistema.\n\n"
            "Equipe GovOportunidades"
        )

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = smtp.sender
    msg["To"] = email

    try:
        with smtplib.SMTP(smtp.host, smtp.port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp.user, smtp.password)
            server.sendmail(smtp.sender, [email], msg.as_string())
    except Exception as exc:
        logger.error("Erro ao enviar e-mail de decisão (%s) para %s: %s", decision, email, exc)


def send_password_reset_email(email: str, reset_token: str) -> None:
    """Envia e-mail transacional síncrono com link único para redefinição de senha."""
    smtp = get_smtp_config()
    if not smtp.is_configured:
        logger.error(
            "Credenciais SMTP não configuradas. E-mail de recuperação de senha não enviado para %s.",
            email,
        )
        raise EmailDeliveryError("Credenciais SMTP não configuradas.")

    reset_url = f"{get_frontend_url()}/redefinir-senha?token={quote(reset_token, safe='')}"
    subject = "Redefinição de senha no GovOportunidades"
    body = (
        "Olá!\n\n"
        "Recebemos uma solicitação para redefinir a senha do seu acesso no GovOportunidades.\n"
        "Para criar uma nova senha, acesse o link abaixo (válido por 1 hora e de uso único):\n\n"
        f"{reset_url}\n\n"
        "Se você não solicitou a redefinição de senha, pode ignorar este e-mail com segurança.\n\n"
        "Equipe GovOportunidades"
    )

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = smtp.sender
    msg["To"] = email

    try:
        with smtplib.SMTP(smtp.host, smtp.port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp.user, smtp.password)
            server.sendmail(smtp.sender, [email], msg.as_string())
    except Exception as exc:
        logger.error("Erro ao enviar e-mail de recuperação de senha para %s: %s", email, exc)
        raise EmailDeliveryError("Falha ao enviar e-mail de recuperação de senha.") from exc


def send_password_changed_email(email: str) -> None:
    """Envia e-mail transacional best-effort avisando que a senha do Usuário foi alterada."""
    smtp = get_smtp_config()
    if not smtp.is_configured:
        logger.warning(
            "Credenciais SMTP não configuradas. E-mail de confirmação de alteração de senha não enviado para %s.",
            email,
        )
        return

    login_url = f"{get_frontend_url()}/login"
    subject = "Sua senha no GovOportunidades foi alterada"
    body = (
        "Olá!\n\n"
        "Informamos que a senha do seu acesso no GovOportunidades foi alterada com sucesso "
        "e todas as sessões anteriores foram encerradas.\n\n"
        f"Para entrar novamente, acesse:\n{login_url}\n\n"
        "Se você não reconhece esta alteração, entre em contato com a administração do sistema "
        "imediatamente.\n\n"
        "Equipe GovOportunidades"
    )

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = smtp.sender
    msg["To"] = email

    try:
        with smtplib.SMTP(smtp.host, smtp.port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp.user, smtp.password)
            server.sendmail(smtp.sender, [email], msg.as_string())
    except Exception as exc:
        logger.error(
            "Erro ao enviar e-mail de confirmação de alteração de senha para %s: %s",
            email,
            exc,
        )
