# Define your item pipelines here
#
# Don't forget to add your pipeline to the ITEM_PIPELINES setting
# See: https://docs.scrapy.org/en/latest/topics/item-pipeline.html


# useful for handling different item types with a single interface
from itemadapter import ItemAdapter
from scrapy.mail import MailSender
try:
    import pymongo  # type: ignore
except Exception:  # pragma: no cover - pymongo é opcional
    pymongo = None
import json
import os
import re
import sqlite3
from datetime import datetime, timezone

import requests
from scrapy.exceptions import DropItem


class MongoDBPipeline:
    collection_name = "scrapy_items"

    def __init__(self, mongo_uri, mongo_db):
        self.mongo_uri = mongo_uri
        self.mongo_db = mongo_db

    @classmethod
    def from_crawler(cls, crawler):
        return cls(
            mongo_uri=crawler.settings.get("MONGO_URI"),
            mongo_db=crawler.settings.get("MONGO_DATABASE", "items"),
        )

    def open_spider(self, spider):
        if pymongo is None:
            spider.logger.error("MongoDBPipeline: pymongo não está instalado. Desabilite este pipeline ou instale pymongo.")
            # Evita quebrar o crawl: inicializa db/client como None
            self.client = None
            self.db = None
            return
        self.client = pymongo.MongoClient(self.mongo_uri)
        self.db = self.client[self.mongo_db]

    def close_spider(self, spider):
        if getattr(self, 'client', None):
            self.client.close()

    def process_item(self, item, spider):
        if getattr(self, 'db', None):
            self.db[self.collection_name].insert_one(ItemAdapter(item).asdict())
        return item

class SQLitePipeline:
    table_name = "matching_editais"

    def __init__(self, db_path: str, keywords: list[str]):
        self.db_path = db_path
        # Normaliza palavras-chave (minúsculas, sem espaços) e remove vazias
        self.keywords = [kw.strip().lower() for kw in keywords if kw and kw.strip()]
        self.conn: sqlite3.Connection | None = None

    @classmethod
    def from_crawler(cls, crawler):
        db_path = crawler.settings.get("EDITAIS_DB_PATH", "editais.db")
        keywords = crawler.settings.getlist("KEY_WORDS") or crawler.settings.get("KEY_WORDS", [])
        # Em alguns setups KEY_WORDS pode vir como string separada por vírgula
        if isinstance(keywords, str):
            keywords = [s.strip() for s in keywords.split(",")]
        return cls(db_path=db_path, keywords=keywords)

    def open_spider(self, spider):
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self.table_name} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE,
                text TEXT,
                matched_keywords TEXT,
                created_at TEXT
            )
            """
        )
        self.conn.commit()

    def close_spider(self, spider):
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass

    def _match_keywords(self, text: str) -> list[str]:
        if not self.keywords:
            return []
        text_l = (text or "").lower()
        return [kw for kw in self.keywords if kw and kw in text_l]

    def process_item(self, item, spider):
        adapter = ItemAdapter(item)
        text = adapter.get("text")
        url = adapter.get("url")
        if not text or not url:
            return item

        matched = self._match_keywords(text)
        # Anexa a informação ao item para consumo por outros pipelines, se desejado
        if matched:
            adapter["matched_keywords"] = matched
            if self.conn:
                try:
                    self.conn.execute(
                        f"INSERT OR IGNORE INTO {self.table_name} (url, text, matched_keywords, created_at) VALUES (?, ?, ?, ?)",
                        (
                            url,
                            text,
                            ", ".join(matched),
                            datetime.now(timezone.utc).isoformat(),
                        ),
                    )
                    self.conn.commit()
                except sqlite3.Error as e:
                    spider.logger.error(f"SQLitePipeline: erro ao inserir {url}: {e}")
        return item


class NotificationPipeline:
    @classmethod
    def from_crawler(cls, crawler):
        mailer = MailSender.from_crawler(crawler)
        mail_to = crawler.settings.getlist("MAIL_TO") or crawler.settings.get("MAIL_TO", [])
        if isinstance(mail_to, str):
            mail_to = [s.strip() for s in mail_to.split(",") if s.strip()]
        key_words = crawler.settings.getlist("KEY_WORDS") or crawler.settings.get("KEY_WORDS", [])
        if isinstance(key_words, str):
            key_words = [s.strip() for s in key_words.split(",") if s.strip()]
        return cls(mailer=mailer, mail_to=mail_to, key_words=key_words)

    def __init__(self, mailer, mail_to: list[str], key_words: list[str]):
        self.mailer = mailer
        self.mail_to = mail_to
        self.key_words = key_words

    def process_item(self, item, spider):
        adapter = ItemAdapter(item)
        text = (adapter.get("text") or "")
        # Calcula as palavras do .env (KEY_WORDS) que realmente aparecem no texto
        text_l = text.lower()
        matched = [kw for kw in self.key_words if kw and kw.lower() in text_l]
        if not matched:
            return item
        if not self.mail_to:
            spider.logger.warning("NotificationPipeline: MAIL_TO vazio; pulando envio de email.")
            return item

        # Anexa ao item para consumo adiante (e possível export)
        adapter["matched_keywords"] = matched

        url = adapter.get("url") or ""
        text = adapter.get("text") or ""
        summary = adapter.get("summary") or ""
        subject = "Nova oportunidade encontrada: " + ", ".join(matched)

        if summary:
            body = (
                "Encontramos uma nova oportunidade que corresponde às palavras-chave: "
                + ", ".join(matched)
                + "\n\n"
                + summary
                + "\n\n"
                + f"Link: {url}\n"
            )
        else:
            body = (
                "Encontramos uma nova oportunidade que corresponde às palavras-chave: "
                + ", ".join(matched)
                + "\n\nDetalhes:\n"
                + f"Link: {url}\n\n"
                + "Texto inicial:\n"
                + text[:500]
                + "\n"
            )
        try:
            self.mailer.send(to=self.mail_to, subject=subject, body=body)
        except Exception as e:
            spider.logger.error(f"NotificationPipeline: falha ao enviar email: {e}")
        return item


class NotificationDedupPipeline:
    """
    Descarta itens já notificados (URL já presente em matching_editais no SQLite).
    Coloque este pipeline antes do SQLitePipeline e NotificationPipeline.
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.conn: sqlite3.Connection | None = None

    @classmethod
    def from_crawler(cls, crawler):
        db_path = crawler.settings.get("EDITAIS_DB_PATH", "editais.db")
        return cls(db_path=db_path)

    def open_spider(self, spider):
        self.conn = sqlite3.connect(self.db_path)
        # Garante a tabela, caso a ordem de pipelines varie
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS matching_editais (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE,
                text TEXT,
                matched_keywords TEXT,
                created_at TEXT
            )
            """
        )
        self.conn.commit()

    def close_spider(self, spider):
        if self.conn:
            try:
                self.conn.close()
            except Exception:
                pass

    def process_item(self, item, spider):
        adapter = ItemAdapter(item)
        url = adapter.get("url")
        if not url or not self.conn:
            return item
        try:
            cur = self.conn.execute("SELECT 1 FROM matching_editais WHERE url = ? LIMIT 1", (url,))
            if cur.fetchone() is not None:
                raise DropItem(f"Item já notificado anteriormente: {url}")
        except sqlite3.Error as e:
            spider.logger.error(f"NotificationDedupPipeline: falha ao consultar DB: {e}")
        return item


class OpenRouterResumePipeline:
    """Chama a API do OpenRouter para resumir o texto do edital em português.

    Insere o resumo no campo ``summary`` do item para que o
    ``NotificationPipeline`` possa incluí-lo no corpo do e-mail.
    Funciona apenas para itens que já possuem ``matched_keywords``.
    """

    OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, api_key: str, model: str, max_text_length: int):
        self.api_key = api_key
        self.model = model
        self.max_text_length = max_text_length

    @classmethod
    def from_crawler(cls, crawler):
        return cls(
            api_key=crawler.settings.get("OPENROUTER_API_KEY", ""),
            model=crawler.settings.get("OPENROUTER_MODEL", "deepseek/deepseek-chat-v3-0324:free"),
            max_text_length=crawler.settings.getint("OPENROUTER_MAX_TEXT_LENGTH", 4000),
        )

    def process_item(self, item, spider):
        adapter = ItemAdapter(item)

        # Só resume itens que tiverem keywords correspondentes
        if not adapter.get("matched_keywords"):
            return item

        if not self.api_key:
            spider.logger.warning(
                "OpenRouterResumePipeline: OPENROUTER_API_KEY não configurada; "
                "pulando resumo."
            )
            return item

        text = (adapter.get("text") or "")[:self.max_text_length]
        if not text.strip():
            return item

        try:
            summary = self._summarize(text)
            adapter["summary"] = summary
            spider.logger.info(
                f"OpenRouterResumePipeline: resumo gerado ({len(summary)} chars) "
                f"para {adapter.get('url')}"
            )
        except Exception as e:
            spider.logger.error(
                f"OpenRouterResumePipeline: falha ao resumir edital: {e}"
            )

        return item

    def _summarize(self, text: str) -> str:
        headers = {
            "Authorization": f"Bearer {self.api_key}"
        }
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Você é um assistente especializado resumo de textos de oportunidades de vagas"
                        "do governo brasileiro. Resuma o texto do edital de forma "
                        "clara e objetiva em português, destacando: objeto da "
                        "oportunidade, local, data de abertura, data de fechamento, "
                        "das propostas, e requisitos principais. Máximo 300 palavras."
                        "O texto deve ser formatado para e-mail."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Resuma o seguinte edital:\n\n{text}",
                },
            ],
        }
        response = requests.post(
            self.OPENROUTER_URL,
            headers=headers,
            data=json.dumps(payload),
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"].strip()


def _read_crawler_setting(crawler, key: str, default: str = "") -> str:
    """Lê configuração do Scrapy com fallback para variável de ambiente."""
    raw = crawler.settings.get(key)
    if raw is None or raw == "":
        raw = os.getenv(key, default)
    return str(raw).strip()


class ConsolidatedNotificationPipeline:
    """
    Pipeline de notificação consolidada por (Usuário, Edital) via API interna.

    Consome `approved_evaluations` e `existing_approved_evaluations` produzidos
    pelo `RelevanceEvaluationPipeline`, agrupa todos os Interesses aprovados por
    `user_id` e envia exatamente uma requisição `POST /api/internal/notifications/send`
    por par (Usuário, Edital).
    """

    DEFAULT_MAX_TEXT_LENGTH = 4000

    def __init__(
        self,
        api_base_url: str,
        api_secret_key: str,
        max_text_length: int = DEFAULT_MAX_TEXT_LENGTH,
    ):
        self.api_base_url = (api_base_url or "").strip().rstrip("/")
        self.api_secret_key = (api_secret_key or "").strip()
        self.max_text_length = max(1, int(max_text_length))

    @classmethod
    def from_crawler(cls, crawler):
        return cls(
            api_base_url=_read_crawler_setting(crawler, "API_BASE_URL"),
            api_secret_key=_read_crawler_setting(crawler, "API_SECRET_KEY"),
            max_text_length=int(
                _read_crawler_setting(
                    crawler, "OPENROUTER_MAX_TEXT_LENGTH", str(cls.DEFAULT_MAX_TEXT_LENGTH)
                )
            ),
        )

    def open_spider(self, spider):
        if not self.api_base_url or not self.api_secret_key:
            spider.logger.warning(
                "ConsolidatedNotificationPipeline: API_BASE_URL ou API_SECRET_KEY "
                "não configurados. Pipeline de notificações desabilitado."
            )

    def process_item(self, item, spider):
        if not self.api_base_url or not self.api_secret_key:
            return item

        adapter = ItemAdapter(item)
        candidates = list(adapter.get("existing_approved_evaluations") or []) + list(
            adapter.get("approved_evaluations") or []
        )
        if not candidates:
            return item

        edital_url = (adapter.get("url") or "").strip()
        if not edital_url:
            return item

        grouped_by_user: dict[int, list[dict]] = {}
        seen_interests_by_user: dict[int, set[int]] = {}
        for entry in candidates:
            user_id = entry.get("user_id")
            interest_id = entry.get("interest_id")
            if user_id is None or interest_id is None:
                continue
            title = (entry.get("interest_title") or entry.get("title") or "").strip()
            if not title:
                continue
            justification = (entry.get("justification") or "").strip()

            uid = int(user_id)
            iid = int(interest_id)
            seen = seen_interests_by_user.setdefault(uid, set())
            if iid in seen:
                continue
            seen.add(iid)

            grouped_by_user.setdefault(uid, []).append(
                {
                    "interest_id": iid,
                    "title": title,
                    "justification": justification,
                }
            )

        if not grouped_by_user:
            return item

        text = adapter.get("text") or ""
        summary = adapter.get("summary") or ""
        for user_id, approved_interests in grouped_by_user.items():
            self._dispatch_notification(
                edital_url=edital_url,
                user_id=user_id,
                approved_interests=approved_interests,
                summary=summary,
                text=text,
                spider=spider,
            )

        return item

    def _dispatch_notification(
        self,
        *,
        edital_url: str,
        user_id: int,
        approved_interests: list[dict],
        summary: str,
        text: str,
        spider,
    ) -> None:
        """Despacha uma única notificação consolidada para a API FastAPI."""
        endpoint = f"{self.api_base_url}/api/internal/notifications/send"
        payload = {
            "user_id": user_id,
            "edital_url": edital_url,
            "approved_interests": approved_interests,
            "summary": summary or "",
            "text": text[: self.max_text_length] if text else "",
        }
        try:
            resp = requests.post(
                endpoint,
                headers={
                    "X-API-Key": self.api_secret_key,
                    "Content-Type": "application/json",
                },
                data=json.dumps(payload),
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            status_val = data.get("status")
            if status_val == "already_sent":
                spider.logger.debug(
                    "ConsolidatedNotificationPipeline: Usuário %s já notificado para %s. Pulando.",
                    user_id,
                    edital_url,
                )
            elif status_val == "ignored":
                spider.logger.info(
                    "ConsolidatedNotificationPipeline: notificação ignorada para Usuário %s (%s): %s",
                    user_id,
                    edital_url,
                    data.get("message", ""),
                )
            elif status_val == "queued":
                spider.logger.info(
                    "ConsolidatedNotificationPipeline: notificação consolidada (%d Interesse(s)) enfileirada para Usuário %s (%s).",
                    len(approved_interests),
                    user_id,
                    edital_url,
                )
        except Exception as e:
            spider.logger.error(
                "ConsolidatedNotificationPipeline: falha ao despachar notificação para Usuário %s (%s): %s",
                user_id,
                edital_url,
                e,
            )


def _normalize_timestamp(value: str | datetime) -> str:
    """Normaliza timestamp ISO 8601 ou datetime para representação canônica em UTC."""
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()


def _merge_intervals(intervals: list[tuple[int, int]], sep_len: int) -> list[tuple[int, int]]:
    """Ordena e mescla intervalos sobrepostos ou cuja distância não exceda o tamanho do separador."""
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda pair: (pair[0], pair[1]))
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + sep_len:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _rendered_length(intervals: list[tuple[int, int]], sep_len: int) -> int:
    """Calcula o comprimento final em caracteres dos trechos mesclados com separadores."""
    if not intervals:
        return 0
    return sum(end - start for start, end in intervals) + sep_len * (len(intervals) - 1)


class RelevanceEvaluationPipeline:
    """
    Pipeline de Avaliação de Relevância em duas etapas com reaproveitamento por versão.

    Fluxo:
      1. ``open_spider``: carrega os Interesses ativos de Usuários aprovados e as
         Avaliações de Relevância já persistidas para a versão atual (`updated_at`)
         via ``GET /api/internal/interests/active``.
      2. ``process_item``: para cada Edital com texto extraível e cada Interesse ativo:
         - Reaproveita decisões já persistidas para `(edital_url, interest_id, updated_at)`.
         - Etapa 1 (triagem rápida): busca case-insensitive de `triage_terms` no texto.
           Se nenhum termo casar, registra rejeição sem chamar o OpenRouter.
         - Etapa 2 (julgamento semântico): monta trecho limitado a `OPENROUTER_MAX_TEXT_LENGTH`
           combinando início do Edital e janelas ao redor dos termos encontrados, e consulta
           o OpenRouter para obter decisão (`approved`/`rejected`) e justificativa em português.
           Em caso de falha do LLM (rede, timeout, 429, 5xx ou JSON inválido), não grava
           avaliação para permitir retentativa no próximo crawl.
      3. Persiste o lote de novas avaliações via ``POST /api/internal/relevance-evaluations``.
    """

    OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
    DEFAULT_MODEL = "deepseek/deepseek-chat-v3-0324:free"
    DEFAULT_MAX_TEXT_LENGTH = 4000
    EXCERPT_SEPARATOR = "\n[...]\n"
    STAGE_1_REJECTION_JUSTIFICATION = "Nenhum termo de triagem encontrado no texto do Edital."

    def __init__(
        self,
        api_base_url: str,
        api_secret_key: str,
        openrouter_api_key: str,
        openrouter_model: str = DEFAULT_MODEL,
        max_text_length: int = DEFAULT_MAX_TEXT_LENGTH,
    ):
        self.api_base_url = (api_base_url or "").strip().rstrip("/")
        self.api_secret_key = (api_secret_key or "").strip()
        self.openrouter_api_key = (openrouter_api_key or "").strip()
        self.openrouter_model = (openrouter_model or self.DEFAULT_MODEL).strip()
        self.max_text_length = max(1, int(max_text_length))
        self.active_interests: list[dict] = []
        self.evaluated_keys: set[tuple[str, int, str]] = set()
        self.existing_evaluations: dict[tuple[str, int, str], dict] = {}

    @classmethod
    def from_crawler(cls, crawler):
        return cls(
            api_base_url=_read_crawler_setting(crawler, "API_BASE_URL"),
            api_secret_key=_read_crawler_setting(crawler, "API_SECRET_KEY"),
            openrouter_api_key=_read_crawler_setting(crawler, "OPENROUTER_API_KEY"),
            openrouter_model=_read_crawler_setting(
                crawler, "OPENROUTER_MODEL", cls.DEFAULT_MODEL
            ),
            max_text_length=int(
                _read_crawler_setting(
                    crawler, "OPENROUTER_MAX_TEXT_LENGTH", str(cls.DEFAULT_MAX_TEXT_LENGTH)
                )
            ),
        )

    # ──────────────────────────────────────────────────────────────────────────
    # Spider lifecycle
    # ──────────────────────────────────────────────────────────────────────────

    def open_spider(self, spider):
        """Carrega Interesses ativos de Usuários aprovados e avaliações já persistidas."""
        self.active_interests = []
        self.evaluated_keys = set()
        self.existing_evaluations = {}

        if not self.api_base_url or not self.api_secret_key:
            spider.logger.warning(
                "RelevanceEvaluationPipeline: API_BASE_URL ou API_SECRET_KEY "
                "não configurados. Avaliação de Relevância desabilitada."
            )
            return

        endpoint = f"{self.api_base_url}/api/internal/interests/active"
        try:
            resp = requests.get(
                endpoint,
                headers={"X-API-Key": self.api_secret_key},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
            interests = data.get("interests", [])
            self.active_interests = list(interests)
            for interest in self.active_interests:
                interest_id = interest["id"]
                norm_updated_at = _normalize_timestamp(interest["updated_at"])
                for ev in interest.get("evaluations", []):
                    key = (ev["edital_url"], interest_id, norm_updated_at)
                    self.evaluated_keys.add(key)
                    self.existing_evaluations[key] = ev
            spider.logger.info(
                "RelevanceEvaluationPipeline: %d Interesse(s) ativo(s) e %d Avaliação(ões) vigente(s) carregada(s).",
                len(self.active_interests),
                len(self.evaluated_keys),
            )
        except Exception as e:
            spider.logger.error(
                "RelevanceEvaluationPipeline: falha ao carregar Interesses ativos da API: %s",
                e,
            )
            self.active_interests = []
            self.evaluated_keys = set()
            self.existing_evaluations = {}

    # ──────────────────────────────────────────────────────────────────────────
    # Item processing
    # ──────────────────────────────────────────────────────────────────────────

    def process_item(self, item, spider):
        adapter = ItemAdapter(item)
        url = (adapter.get("url") or "").strip()
        text = adapter.get("text") or ""

        if not url or not text.strip():
            spider.logger.warning(
                "RelevanceEvaluationPipeline: Edital descartado por ausência de URL ou texto extraível (%s).",
                url or "<sem URL>",
            )
            raise DropItem(f"Edital sem URL ou texto extraível: {url or '<sem URL>'}")

        if not self.active_interests:
            adapter["approved_evaluations"] = []
            adapter["existing_approved_evaluations"] = []
            return item

        new_evaluations: list[dict] = []
        existing_approved_evaluations: list[dict] = []

        for interest in self.active_interests:
            interest_id = interest["id"]
            updated_at = interest["updated_at"]
            norm_updated_at = _normalize_timestamp(updated_at)
            eval_key = (url, interest_id, norm_updated_at)

            # Reaproveitamento por versão: se já avaliado nesta versão do Interesse, pula reavaliação
            if eval_key in self.evaluated_keys:
                existing_ev = self.existing_evaluations.get(eval_key)
                if existing_ev and existing_ev.get("decision") == "approved":
                    existing_approved_evaluations.append(
                        {
                            **existing_ev,
                            "interest_id": interest_id,
                            "user_id": interest.get("user_id"),
                            "interest_title": interest.get("title", ""),
                        }
                    )
                continue

            matched_terms = self._match_triage_terms(text, interest.get("triage_terms") or [])

            if not matched_terms:
                new_evaluations.append(
                    {
                        "edital_url": url,
                        "interest_id": interest_id,
                        "interest_updated_at": updated_at,
                        "stage_1_passed": False,
                        "decision": "rejected",
                        "justification": self.STAGE_1_REJECTION_JUSTIFICATION,
                    }
                )
                continue

            excerpt = self._build_context_excerpt(text, matched_terms)
            judgment = self._evaluate_with_openrouter(
                interest=interest,
                excerpt=excerpt,
                matched_terms=matched_terms,
                edital_url=url,
                spider=spider,
            )
            if judgment is None:
                # Falha segura para retentativa: não grava nem persiste avaliação para este par
                continue

            decision, justification = judgment
            new_evaluations.append(
                {
                    "edital_url": url,
                    "interest_id": interest_id,
                    "interest_updated_at": updated_at,
                    "stage_1_passed": True,
                    "decision": decision,
                    "justification": justification,
                }
            )

        approved_evaluations: list[dict] = []
        if new_evaluations:
            interests_by_id = {
                interest["id"]: interest for interest in self.active_interests
            }
            if self._persist_evaluations(new_evaluations, spider):
                for ev in new_evaluations:
                    key = (
                        ev["edital_url"],
                        ev["interest_id"],
                        _normalize_timestamp(ev["interest_updated_at"]),
                    )
                    self.evaluated_keys.add(key)
                    self.existing_evaluations[key] = ev
                    if ev["decision"] == "approved":
                        interest = interests_by_id.get(ev["interest_id"], {})
                        approved_evaluations.append(
                            {
                                **ev,
                                "user_id": interest.get("user_id"),
                                "interest_title": interest.get("title", ""),
                            }
                        )

        adapter["approved_evaluations"] = approved_evaluations
        adapter["existing_approved_evaluations"] = existing_approved_evaluations
        return item

    # ──────────────────────────────────────────────────────────────────────────
    # Etapa 1 – Triagem rápida por termos
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _match_triage_terms(text: str, triage_terms: list[str]) -> list[str]:
        """Retorna os termos de triagem não vazios encontrados no texto (case-insensitive)."""
        text_cf = text.casefold()
        matched: list[str] = []
        for raw_term in triage_terms:
            term = (raw_term or "").strip()
            if not term:
                continue
            if term.casefold() in text_cf:
                matched.append(term)
        return matched

    # ──────────────────────────────────────────────────────────────────────────
    # Etapa 2 – Montagem de trecho de contexto + Julgamento semântico
    # ──────────────────────────────────────────────────────────────────────────

    def _build_context_excerpt(self, text: str, matched_terms: list[str]) -> str:
        """
        Constrói um trecho de contexto de até `max_text_length` caracteres combinando:
        1. A porção inicial do Edital, e
        2. Janelas de contexto ao redor das ocorrências dos termos de triagem casados,
           mesclando/deduplicando sobreposições de forma limpa.
        """
        max_len = self.max_text_length
        if len(text) <= max_len:
            return text

        sep = self.EXCERPT_SEPARATOR
        sep_len = len(sep)
        opening_budget = max_len // 2

        # Coleta todas as ocorrências (start, end, term_key) ordenadas por posição
        occurrences: list[tuple[int, int, str]] = []
        for term in matched_terms:
            term_key = term.casefold()
            for match in re.finditer(re.escape(term), text, flags=re.IGNORECASE):
                occurrences.append((match.start(), match.end(), term_key))

        if not occurrences:
            return text[:max_len]

        occurrences.sort(key=lambda item: (item[0], item[1]))
        tail_occurrences = [occ for occ in occurrences if occ[1] > opening_budget]

        if not tail_occurrences:
            return text[:max_len]

        # Prioriza a primeira ocorrência além da abertura para cada termo distinto
        prioritized: list[tuple[int, int]] = []
        seen_terms: set[str] = set()
        rest: list[tuple[int, int]] = []
        for start, end, term_key in tail_occurrences:
            if term_key not in seen_terms:
                seen_terms.add(term_key)
                prioritized.append((start, end))
            else:
                rest.append((start, end))
        prioritized.extend(rest)

        selected: list[tuple[int, int]] = [(0, opening_budget)]
        remaining_initial = max_len - opening_budget
        default_pad = min(300, max(20, (remaining_initial - sep_len) // 2))

        for m_start, m_end in prioritized:
            if any(s <= m_start and m_end <= e for s, e in selected):
                continue

            w_start = max(0, m_start - default_pad)
            w_end = min(len(text), m_end + default_pad)
            candidate = _merge_intervals(selected + [(w_start, w_end)], sep_len)
            if _rendered_length(candidate, sep_len) <= max_len:
                selected = candidate
                continue

            avail = max_len - _rendered_length(selected, sep_len)
            if avail <= 0:
                break

            touches_existing = any(
                m_start <= e + sep_len and m_end + sep_len >= s for s, e in selected
            )
            overhead = 0 if touches_existing else sep_len
            usable = avail - overhead
            match_len = m_end - m_start
            if usable >= match_len:
                extra = usable - match_len
                left_pad = extra // 2
                right_pad = extra - left_pad
                sw_start = max(0, m_start - left_pad)
                sw_end = min(len(text), m_end + right_pad)
                # Reaproveita eventual sobra caso a janela encoste nos limites do texto
                used = sw_end - sw_start
                if used < usable:
                    deficit = usable - used
                    if sw_start > 0:
                        sw_start = max(0, sw_start - deficit)
                    elif sw_end < len(text):
                        sw_end = min(len(text), sw_end + deficit)
                candidate = _merge_intervals(selected + [(sw_start, sw_end)], sep_len)
                if _rendered_length(candidate, sep_len) <= max_len:
                    selected = candidate

        # Expande o trecho inicial caso haja orçamento remanescente
        spare = max_len - _rendered_length(selected, sep_len)
        if spare > 0 and selected:
            first_start, first_end = selected[0]
            expanded_first = (first_start, min(len(text), first_end + spare))
            candidate = _merge_intervals([expanded_first] + selected[1:], sep_len)
            if _rendered_length(candidate, sep_len) <= max_len:
                selected = candidate

        excerpt = sep.join(text[s:e] for s, e in selected)
        if len(excerpt) > max_len:
            excerpt = excerpt[:max_len]
        return excerpt

    @staticmethod
    def _parse_llm_judgment(content: str) -> tuple[str, str]:
        """Faz parse defensivo do JSON retornado pelo OpenRouter e valida decisão e justificativa."""
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Resposta vazia do OpenRouter.")

        cleaned = content.strip()
        fence_match = re.match(
            r"^```(?:json)?\s*(.*?)\s*```$",
            cleaned,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if fence_match:
            cleaned = fence_match.group(1).strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            start_idx = cleaned.find("{")
            end_idx = cleaned.rfind("}")
            if start_idx == -1 or end_idx == -1 or end_idx <= start_idx:
                raise
            parsed = json.loads(cleaned[start_idx : end_idx + 1])

        if not isinstance(parsed, dict):
            raise ValueError("Resposta JSON do OpenRouter não é um objeto.")

        decision_raw = parsed.get("decision")
        if not isinstance(decision_raw, str):
            raise ValueError("Campo 'decision' ausente ou inválido na resposta do OpenRouter.")
        decision = decision_raw.strip().lower()
        if decision not in {"approved", "rejected"}:
            raise ValueError(f"Decisão inválida retornada pelo OpenRouter: {decision_raw!r}")

        justification_raw = parsed.get("justification")
        if not isinstance(justification_raw, str) or not justification_raw.strip():
            raise ValueError("Campo 'justification' ausente ou vazio na resposta do OpenRouter.")
        justification = justification_raw.strip()

        return decision, justification

    def _evaluate_with_openrouter(
        self,
        *,
        interest: dict,
        excerpt: str,
        matched_terms: list[str],
        edital_url: str,
        spider,
    ) -> tuple[str, str] | None:
        """Executa o julgamento semântico (Etapa 2) no OpenRouter; retorna None em falhas."""
        interest_id = interest.get("id")
        if not self.openrouter_api_key:
            spider.logger.error(
                "RelevanceEvaluationPipeline: OPENROUTER_API_KEY não configurada; "
                "avaliação semântica do Interesse %s para %s será retentada em execução futura.",
                interest_id,
                edital_url,
            )
            return None

        headers = {
            "Authorization": f"Bearer {self.openrouter_api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/MatheusNascimentoti99/govOportunidadesScraping",
            "X-Title": "GovOportunidades Crawler",
        }
        payload = {
            "model": self.openrouter_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Você é um avaliador especializado em Editais e oportunidades do governo brasileiro. "
                        "Realize a Avaliação de Relevância comparando o Interesse do Usuário com o trecho do Edital. "
                        "Responda EXCLUSIVAMENTE com um JSON válido contendo as chaves "
                        '"decision" ("approved" ou "rejected") e "justification" (justificativa objetiva em português). '
                        'Use "approved" somente quando o Edital corresponder ao critério do Interesse; '
                        'caso contrário, use "rejected".'
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Interesse do Usuário:\n"
                        f"- Título: {interest.get('title', '')}\n"
                        f"- Descrição: {interest.get('description', '')}\n"
                        f"- Termos de triagem encontrados: {', '.join(matched_terms)}\n\n"
                        f"Trecho do Edital:\n{excerpt}"
                    ),
                },
            ],
        }

        try:
            resp = requests.post(
                self.OPENROUTER_URL,
                headers=headers,
                data=json.dumps(payload),
                timeout=60,
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return self._parse_llm_judgment(content)
        except Exception as e:
            spider.logger.error(
                "RelevanceEvaluationPipeline: falha na Etapa 2 (OpenRouter) para Interesse %s e Edital %s: %s",
                interest_id,
                edital_url,
                e,
            )
            return None

    # ──────────────────────────────────────────────────────────────────────────
    # Persistência em lote na API interna
    # ──────────────────────────────────────────────────────────────────────────

    def _persist_evaluations(self, evaluations: list[dict], spider) -> bool:
        """Persiste um lote de Avaliações de Relevância via POST /api/internal/relevance-evaluations."""
        if not self.api_base_url or not self.api_secret_key:
            spider.logger.warning(
                "RelevanceEvaluationPipeline: API_BASE_URL ou API_SECRET_KEY ausentes; "
                "não foi possível persistir Avaliações de Relevância."
            )
            return False

        endpoint = f"{self.api_base_url}/api/internal/relevance-evaluations"
        payload = {"evaluations": evaluations}
        try:
            resp = requests.post(
                endpoint,
                headers={
                    "X-API-Key": self.api_secret_key,
                    "Content-Type": "application/json",
                },
                data=json.dumps(payload),
                timeout=30,
            )
            resp.raise_for_status()
            return True
        except Exception as e:
            spider.logger.error(
                "RelevanceEvaluationPipeline: falha ao persistir %d Avaliação(ões) de Relevância: %s",
                len(evaluations),
                e,
            )
            return False

