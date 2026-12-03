"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/auth-api";
import {
  NOTIFICATIONS_PAGE_SIZE,
  fetchSentNotifications,
  type MatchedNotificationInterest,
  type SentNotification,
} from "@/lib/notifications-api";
import type { InterestStatus } from "@/lib/interests-api";

const DEFAULT_COMM_ERROR = "Erro de comunicação com o servidor. Tente novamente.";

const NUMBER_FORMATTER = new Intl.NumberFormat("pt-BR");

const INTEREST_STATUS_META: Record<InterestStatus, { label: string; className: string }> = {
  active: { label: "Ativo", className: "status-badge status-approved" },
  paused: { label: "Pausado", className: "status-badge status-pending" },
};

const SENT_AT_FORMATTER = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "short",
  timeStyle: "short",
});

function getErrorMessage(err: unknown, fallback = DEFAULT_COMM_ERROR): string {
  return err instanceof ApiError ? err.message : fallback;
}

function formatSentAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return SENT_AT_FORMATTER.format(date);
}

interface EditalLink {
  href: string | null;
  label: string;
}

function parseEditalLink(rawUrl: string): EditalLink {
  try {
    const url = new URL(rawUrl);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return { href: null, label: rawUrl };
    }
    const numericId = url.pathname.match(/\/(\d+)\/?$/);
    return {
      href: rawUrl,
      label: numericId ? `Edital #${numericId[1]}` : rawUrl,
    };
  } catch {
    return { href: null, label: rawUrl };
  }
}

function EditalCell({ url, id }: { url: string; id: string }) {
  const { href, label } = parseEditalLink(url);

  if (!href) {
    return (
      <span id={id} className="edital-link-fallback" title={url}>
        {label}
      </span>
    );
  }

  return (
    <a
      id={id}
      className="edital-link"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={url}
    >
      {label}
    </a>
  );
}

function MatchedInterestsCell({
  interests,
  editalElementId,
}: {
  interests: MatchedNotificationInterest[];
  editalElementId: string;
}) {
  if (interests.length === 0) {
    return <span className="muted-action">Interesse removido</span>;
  }

  return (
    <div className="matched-interests-cell">
      <ul className="matched-interests" aria-label="Interesses relacionados">
        {interests.map((interest) => {
          const meta = INTEREST_STATUS_META[interest.status];
          return (
            <li key={interest.interest_id} className="matched-interest">
              <span className="term-chip">{interest.title}</span>
              <span className={meta.className}>{meta.label}</span>
            </li>
          );
        })}
      </ul>
      <details className="justifications-disclosure">
        <summary className="justifications-summary" aria-describedby={editalElementId}>
          {`Ver justificativas (${interests.length})`}
        </summary>
        <ul className="justifications-list" aria-label="Justificativas da Inteligência Artificial">
          {interests.map((interest) => {
            const justification = (interest.justification ?? "").trim();
            return (
              <li key={interest.interest_id} className="justification-item">
                <strong className="justification-interest-title">{interest.title}</strong>
                {justification ? (
                  <p className="justification-text">{justification}</p>
                ) : (
                  <p className="muted-action">Sem justificativa registrada.</p>
                )}
              </li>
            );
          })}
        </ul>
      </details>
    </div>
  );
}

function SentNotificationRow({ notification }: { notification: SentNotification }) {
  const editalElementId = `notification-edital-${notification.id}`;

  return (
    <tr>
      <td className="sent-at-cell">
        <time dateTime={notification.sent_at}>{formatSentAt(notification.sent_at)}</time>
      </td>
      <td>
        <EditalCell id={editalElementId} url={notification.edital_url} />
      </td>
      <td>
        <MatchedInterestsCell
          interests={notification.matched_interests}
          editalElementId={editalElementId}
        />
      </td>
    </tr>
  );
}

interface NotificationsPageState {
  notifications: SentNotification[];
  total: number;
  limit: number;
  offset: number;
}

interface SentNotificationsPanelProps {
  /**
   * Incrementar quando o Usuário realiza uma mutação bem-sucedida nos Interesses,
   * para que o histórico de Editais enviados refaça a busca da página atual.
   */
  refreshKey?: number;
}

export function SentNotificationsPanel({ refreshKey = 0 }: SentNotificationsPanelProps) {
  const [offset, setOffset] = useState<number>(0);
  const [reloadNonce, setReloadNonce] = useState<number>(0);
  const [page, setPage] = useState<NotificationsPageState>({
    notifications: [],
    total: 0,
    limit: NOTIFICATIONS_PAGE_SIZE,
    offset: 0,
  });
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const skipPageBackoffRef = useRef<boolean>(false);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    setLoading(true);

    const shouldBackoffFromEmptyPage = !skipPageBackoffRef.current;

    fetchSentNotifications({
      limit: NOTIFICATIONS_PAGE_SIZE,
      offset,
      signal: controller.signal,
    })
      .then((data) => {
        setErrorMessage(null);
        if (data.notifications.length === 0 && offset > 0 && shouldBackoffFromEmptyPage) {
          setOffset((prev) => Math.max(0, prev - NOTIFICATIONS_PAGE_SIZE));
          return;
        }
        if (active) {
          setPage({
            notifications: data.notifications,
            total: data.total,
            limit: data.limit ?? NOTIFICATIONS_PAGE_SIZE,
            offset: data.offset ?? offset,
          });
        }
      })
      .catch((err) => {
        if (active) {
          setErrorMessage(
            getErrorMessage(err, "Não foi possível carregar as notificações enviadas."),
          );
        }
      })
      .finally(() => {
        skipPageBackoffRef.current = false;
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [offset, reloadNonce, refreshKey]);

  function handlePreviousPage() {
    if (loading || offset === 0) return;
    setErrorMessage(null);
    setLoading(true);
    skipPageBackoffRef.current = true;
    setOffset((prev) => Math.max(0, prev - NOTIFICATIONS_PAGE_SIZE));
    setPage((prev) => ({ ...prev, notifications: [] }));
  }

  function handleNextPage() {
    if (loading || page.offset + page.limit >= page.total) return;
    setErrorMessage(null);
    setLoading(true);
    skipPageBackoffRef.current = true;
    setOffset((prev) => prev + NOTIFICATIONS_PAGE_SIZE);
    setPage((prev) => ({ ...prev, notifications: [] }));
  }

  function handleRetry() {
    if (loading) return;
    setErrorMessage(null);
    setLoading(true);
    setReloadNonce((prev) => prev + 1);
  }

  const hasPrevious = page.offset > 0;
  const hasNext = page.offset + page.limit < page.total;
  const rangeSummary =
    page.notifications.length > 0
      ? `Exibindo ${NUMBER_FORMATTER.format(page.offset + 1)}–${NUMBER_FORMATTER.format(
          page.offset + page.notifications.length,
        )} de ${NUMBER_FORMATTER.format(page.total)}`
      : `Exibindo 0 de ${NUMBER_FORMATTER.format(page.total)}`;

  return (
    <section className="card" aria-labelledby="sent-notifications-title" aria-busy={loading}>
      <div className="section-header">
        <h2 id="sent-notifications-title" className="panel-title">
          Notificações enviadas
        </h2>
        <p className="panel-text">
          Editais que já geraram uma notificação consolidada por e-mail para você.
        </p>
      </div>

      {errorMessage && !loading && (
        <div role="alert" className="alert alert-error">
          {errorMessage}
        </div>
      )}

      {loading ? (
        <p className="loading-state" aria-live="polite">
          Carregando notificações enviadas...
        </p>
      ) : errorMessage && page.notifications.length === 0 ? (
        <div className="panel-actions pagination-error-actions">
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleRetry}>
            Tentar novamente
          </button>
          {offset > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={handlePreviousPage}
            >
              Anterior
            </button>
          )}
        </div>
      ) : (
        <>
          {errorMessage && (
            <div className="panel-actions pagination-error-actions">
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleRetry}>
                Tentar novamente
              </button>
            </div>
          )}
          {page.total === 0 ? (
            <div className="empty-state" aria-live="polite">
              <h3 className="empty-state-title">Nenhuma notificação enviada</h3>
              <p className="panel-text">
                Quando um Edital relevante for enviado por e-mail, ele aparecerá aqui.
              </p>
            </div>
          ) : page.notifications.length === 0 ? (
            <div className="empty-state" aria-live="polite">
              <h3 className="empty-state-title">Nenhum edital nesta página</h3>
              <p className="panel-text">
                Volte para a página anterior para ver as notificações disponíveis.
              </p>
            </div>
          ) : (
            <div className="table-wrapper">
              <table className="users-table sent-notifications-table">
                <caption className="sr-only">Editais enviados por e-mail</caption>
                <thead>
                  <tr>
                    <th scope="col">Enviado em</th>
                    <th scope="col">Edital</th>
                    <th scope="col">Interesses relacionados</th>
                  </tr>
                </thead>
                <tbody>
                  {page.notifications.map((notification) => (
                    <SentNotificationRow key={notification.id} notification={notification} />
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {page.total > 0 && (
            <nav className="pagination-bar" aria-label="Paginação das notificações enviadas">
              <p className="pagination-summary" aria-live="polite">
                {rangeSummary}
              </p>
              <div className="pagination-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={!hasPrevious}
                  onClick={handlePreviousPage}
                >
                  Anterior
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={!hasNext}
                  onClick={handleNextPage}
                >
                  Próxima
                </button>
              </div>
            </nav>
          )}
        </>
      )}
    </section>
  );
}
