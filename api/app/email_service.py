"""
email_service.py – Envio de e-mails transacionais via SMTP (aprovação/recusa de Usuários).
"""
from __future__ import annotations

import logging
import smtplib
from email.mime.text import MIMEText
from typing import Literal

from .settings import (
    get_frontend_url,
    get_smtp_from,
    get_smtp_host,
    get_smtp_pass,
    get_smtp_port,
    get_smtp_user,
)

logger = logging.getLogger("uvicorn.error")

RegistrationDecision = Literal["approved", "rejected"]


def send_registration_decision_email(email: str, decision: RegistrationDecision) -> None:
    """Envia e-mail SMTP comunicando aprovação ou recusa do cadastro de um Usuário."""
    smtp_user = get_smtp_user()
    smtp_pass = get_smtp_pass()
    if not smtp_user or not smtp_pass:
        logger.warning(
            "Credenciais SMTP não configuradas. E-mail de decisão (%s) não enviado para %s.",
            decision,
            email,
        )
        return

    smtp_from = get_smtp_from() or smtp_user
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
    msg["From"] = smtp_from
    msg["To"] = email

    try:
        with smtplib.SMTP(get_smtp_host(), get_smtp_port(), timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_from, [email], msg.as_string())
    except Exception as exc:
        logger.error("Erro ao enviar e-mail de decisão (%s) para %s: %s", decision, email, exc)
