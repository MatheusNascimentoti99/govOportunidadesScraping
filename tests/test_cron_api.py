"""
Testes HTTP do endpoint de cron do crawler – tests/test_cron_api.py
===================================================================
Valida a autenticação pelo header da Vercel e a execução do spider em
subprocesso, sem depender de rede ou do Scrapy real.
"""
from __future__ import annotations

import subprocess
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

CRON_PATH = "/api/internal/cron/scrape"


def test_cron_scrape_requires_configured_secret(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("CRON_SECRET", raising=False)

    resp = client.get(CRON_PATH, headers={"Authorization": "Bearer qualquer"})

    assert resp.status_code == 503


def test_cron_scrape_rejects_missing_authorization(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")

    resp = client.get(CRON_PATH)

    assert resp.status_code == 403


def test_cron_scrape_rejects_wrong_secret(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")

    resp = client.get(CRON_PATH, headers={"Authorization": "Bearer segredo-errado"})

    assert resp.status_code == 403


def test_cron_scrape_runs_spider_in_subprocess(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")
    monkeypatch.setenv("SCRAPE_TIMEOUT_SECONDS", "120")
    completed = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="crawl ok", stderr=""
    )

    with patch("api.app.cron_routes.subprocess.run", return_value=completed) as run:
        resp = client.get(
            CRON_PATH, headers={"Authorization": "Bearer segredo-de-teste"}
        )

    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    args, kwargs = run.call_args
    command = args[0]
    assert command[:4] == [sys.executable, "-m", "scrapy", "crawl"]
    assert command[4] == "edital"
    assert "CLOSESPIDER_TIMEOUT=120" in command
    assert kwargs["timeout"] == 150


def test_cron_scrape_returns_500_when_spider_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")
    completed = subprocess.CompletedProcess(
        args=[], returncode=1, stdout="", stderr="falha no crawl"
    )

    with patch("api.app.cron_routes.subprocess.run", return_value=completed):
        resp = client.get(
            CRON_PATH, headers={"Authorization": "Bearer segredo-de-teste"}
        )

    assert resp.status_code == 500
    assert resp.json()["detail"]["returncode"] == 1


def test_cron_scrape_returns_504_on_subprocess_timeout(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")
    monkeypatch.setenv("SCRAPE_TIMEOUT_SECONDS", "60")

    with patch(
        "api.app.cron_routes.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="scrapy", timeout=90),
    ):
        resp = client.get(
            CRON_PATH, headers={"Authorization": "Bearer segredo-de-teste"}
        )

    assert resp.status_code == 504
