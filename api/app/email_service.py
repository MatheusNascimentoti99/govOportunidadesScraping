"""
email_service.py – Envio de e-mails transacionais via SMTP (aprovação/recusa de Usuários).
"""
from __future__ import annotations

import logging
import smtplib
from email.mime.text import MIMEText
from typing import Literal

from .settings import get_frontend_url, get_smtp_config

logger = logging.getLogger("uvicorn.error")

RegistrationDecision = Literal["approved", "rejected"]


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
