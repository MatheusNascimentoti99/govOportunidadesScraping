"""
Testes HTTP do projeto independente do scraper – tests/test_cron_api.py
========================================================================
Valida que a rota de cron foi removida da API principal e que o projeto
independente em ``scraper/`` autentica o header da Vercel e executa o
spider em subprocesso, sem depender de rede ou do Scrapy real.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from scraper.api.index import app as scraper_app

CRON_PATH = "/api/cron/scrape"


@pytest.fixture()
def scraper_client() -> TestClient:
    return TestClient(scraper_app)


def test_main_api_does_not_expose_cron_route(client: TestClient):
    resp = client.get("/api/internal/cron/scrape")
    assert resp.status_code == 404


def test_scraper_health(scraper_client: TestClient):
    resp = scraper_client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "service": "scraper"}


def test_cron_scrape_requires_configured_secret(
    scraper_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("CRON_SECRET", raising=False)

    resp = scraper_client.get(CRON_PATH, headers={"Authorization": "Bearer qualquer"})

    assert resp.status_code == 503


def test_cron_scrape_rejects_missing_authorization(
    scraper_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")

    resp = scraper_client.get(CRON_PATH)

    assert resp.status_code == 403


def test_cron_scrape_rejects_wrong_secret(
    scraper_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")

    resp = scraper_client.get(
        CRON_PATH, headers={"Authorization": "Bearer segredo-errado"}
    )

    assert resp.status_code == 403


def test_cron_scrape_runs_spider_in_subprocess(
    scraper_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")
    monkeypatch.setenv("SCRAPE_TIMEOUT_SECONDS", "120")
    completed = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="crawl ok", stderr=""
    )

    with patch("scraper.api.index.subprocess.run", return_value=completed) as run:
        resp = scraper_client.get(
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
    assert Path(kwargs["cwd"]).name == "scraper"


def test_cron_scrape_returns_500_when_spider_fails(
    scraper_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")
    completed = subprocess.CompletedProcess(
        args=[], returncode=1, stdout="", stderr="falha no crawl"
    )

    with patch("scraper.api.index.subprocess.run", return_value=completed):
        resp = scraper_client.get(
            CRON_PATH, headers={"Authorization": "Bearer segredo-de-teste"}
        )

    assert resp.status_code == 500
    assert resp.json()["detail"]["returncode"] == 1


def test_cron_scrape_returns_504_on_subprocess_timeout(
    scraper_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("CRON_SECRET", "segredo-de-teste")
    monkeypatch.setenv("SCRAPE_TIMEOUT_SECONDS", "60")

    with patch(
        "scraper.api.index.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="scrapy", timeout=90),
    ):
        resp = scraper_client.get(
            CRON_PATH, headers={"Authorization": "Bearer segredo-de-teste"}
        )

    assert resp.status_code == 504
