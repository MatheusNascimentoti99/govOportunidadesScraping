"""
email_service.py – Envio de e-mails transacionais via SMTP (decisão de cadastro e recuperação de senha).
"""
from __future__ import annotations

import json
import logging
import smtplib
from email.mime.text import MIMEText
from typing import Any, Literal, Sequence
from urllib.parse import quote

import requests

from .settings import (
    get_frontend_url,
    get_openrouter_api_key,
    get_openrouter_max_text_length,
    get_openrouter_model,
    get_smtp_config,
)

logger = logging.getLogger("uvicorn.error")

UserStatusDecision = Literal["approved", "rejected"]


class EmailDeliveryError(RuntimeError):
    """Erro levantado quando o envio de um e-mail transacional obrigatório falha."""


def _send_plain_text_email(smtp, recipient: str, subject: str, body: str) -> None:
    """Monta mensagem UTF-8 plain-text e envia via SMTP com STARTTLS."""
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = smtp.sender
    msg["To"] = recipient

    with smtplib.SMTP(smtp.host, smtp.port, timeout=15) as server:
        server.ehlo()
        server.starttls()
        server.login(smtp.user, smtp.password)
        server.sendmail(smtp.sender, [recipient], msg.as_string())


def send_user_status_email(email: str, decision: UserStatusDecision) -> None:
    """Envia e-mail SMTP best-effort comunicando aprovação ou recusa do Status do Usuário."""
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
        subject = "Seu acesso no GovOportunidades foi aprovado"
        body = (
            "Olá!\n\n"
            "Seu acesso ao GovOportunidades foi aprovado por um Admin.\n"
            "Você já pode fazer login no painel web para gerenciar seus Interesses e acompanhar "
            "Editais relevantes:\n\n"
            f"{panel_url}\n\n"
            "Equipe GovOportunidades"
        )
    else:
        subject = "Atualização sobre seu acesso no GovOportunidades"
        body = (
            "Olá!\n\n"
            "Informamos que seu acesso ao GovOportunidades foi recusado por um Admin.\n\n"
            "Caso considere que houve algum engano ou queira solicitar revisão, entre em contato "
            "com a administração do sistema.\n\n"
            "Equipe GovOportunidades"
        )

    try:
        _send_plain_text_email(smtp, email, subject, body)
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

    try:
        _send_plain_text_email(smtp, email, subject, body)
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

    try:
        _send_plain_text_email(smtp, email, subject, body)
    except Exception as exc:
        logger.error(
            "Erro ao enviar e-mail de confirmação de alteração de senha para %s: %s",
            email,
            exc,
        )


def summarize_edital_with_openrouter(text: str) -> str:
    """Gera resumo executivo do texto do Edital via OpenRouter."""
    api_key = get_openrouter_api_key()
    if not api_key or not text.strip():
        logger.warning("API Key da OpenRouter não configurada ou texto vazio. Resumo não gerado.")
        return ""

    truncated_text = text[: get_openrouter_max_text_length()]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/MatheusNascimentoti99/govOportunidadesScraping",
        "X-Title": "GovOportunidades API",
    }
    payload = {
        "model": get_openrouter_model(),
        "messages": [
            {
                "role": "system",
                "content": (
                    "Você é um assistente especializado em resumo de textos de oportunidades e editais "
                    "do governo brasileiro. Resuma o texto do edital de forma "
                    "clara e objetiva em português, destacando: objeto da "
                    "oportunidade, órgão responsável, local, prazos/datas principais "
                    "e requisitos básicos. Máximo 300 palavras. "
                    "O texto deve ser formatado de forma limpa para leitura em e-mail."
                ),
            },
            {
                "role": "user",
                "content": f"Resuma o seguinte edital:\n\n{truncated_text}",
            },
        ],
    }
    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            data=json.dumps(payload),
            timeout=45,
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["choices"][0]["message"]["content"]).strip()
    except Exception as exc:
        logger.error("Erro ao gerar resumo via OpenRouter: %s", exc)
        return ""


def send_consolidated_notification_email(
    *,
    email: str,
    edital_url: str,
    approved_interests: Sequence[dict[str, Any]],
    summary: str = "",
    text: str = "",
) -> None:
    """
    Envia um único e-mail consolidado por (Usuário, Edital) com link, resumo,
    Interesses aprovados com justificativa e link para o painel web.
    """
    smtp = get_smtp_config()
    if not smtp.is_configured:
        logger.warning(
            "Credenciais SMTP não configuradas. Notificação consolidada não enviada para %s.",
            email,
        )
        return

    final_summary = summary.strip()
    if not final_summary and text.strip():
        final_summary = summarize_edital_with_openrouter(text)

    if final_summary:
        details = final_summary
    elif text.strip():
        details = f"Texto inicial:\n{text.strip()[:500]}"
    else:
        details = "Detalhes disponíveis no link do Edital."

    interest_blocks: list[str] = []
    titles: list[str] = []
    for item in approved_interests:
        title = str(item.get("title", "")).strip() or "Interesse"
        justification = (
            str(item.get("justification", "")).strip()
            or "Aprovado na Avaliação de Relevância."
        )
        titles.append(title)
        interest_blocks.append(f"- {title}\n  Justificativa: {justification}")

    interests_section = "\n\n".join(interest_blocks)
    panel_url = get_frontend_url()

    if len(titles) == 1:
        subject = f"Novo Edital relevante: {titles[0]}"
        intro = "Encontramos um novo Edital relevante para o seu Interesse:"
    else:
        preview = ", ".join(titles[:2])
        suffix = f" (+{len(titles) - 2})" if len(titles) > 2 else ""
        subject = f"Novo Edital relevante para {len(titles)} Interesses: {preview}{suffix}"
        intro = "Encontramos um novo Edital relevante para os seus Interesses:"

    body = (
        "Olá!\n\n"
        f"{intro}\n\n"
        f"Link do Edital:\n{edital_url}\n\n"
        "Resumo do Edital:\n"
        f"{details}\n\n"
        "Interesses aprovados e justificativas:\n"
        f"{interests_section}\n\n"
        "────────────────────────────────────────────\n"
        "Para gerenciar ou pausar seus Interesses, acesse o painel web:\n"
        f"{panel_url}\n\n"
        "Equipe GovOportunidades"
    )

    try:
        _send_plain_text_email(smtp, email, subject, body)
    except Exception as exc:
        logger.error(
            "Erro ao enviar e-mail consolidado de Edital (%s) para %s: %s",
            edital_url,
            email,
            exc,
        )
