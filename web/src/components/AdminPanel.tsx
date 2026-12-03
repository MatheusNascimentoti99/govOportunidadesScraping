"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  approveAdminUser,
  fetchAdminUsers,
  rejectAdminUser,
  type AdminUser,
} from "@/lib/admin-api";
import {
  ApiError,
  fetchCurrentUser,
  type AuthenticatedUser,
  type UserStatus,
} from "@/lib/auth-api";
import { PageShell } from "./PageShell";
import { TopBar } from "./TopBar";

type AdminUserAction = "approve" | "reject";

const STATUS_META: Record<UserStatus, { label: string; className: string }> = {
  pending: { label: "Pendente", className: "status-badge status-pending" },
  approved: { label: "Aprovado", className: "status-badge status-approved" },
  rejected: { label: "Recusado", className: "status-badge status-rejected" },
};

const ACTION_CONFIG: Record<
  AdminUserAction,
  {
    execute: (userId: number) => Promise<AdminUser>;
    successMessage: (email: string) => string;
  }
> = {
  approve: {
    execute: approveAdminUser,
    successMessage: (email) => `Usuário ${email} aprovado com sucesso.`,
  },
  reject: {
    execute: rejectAdminUser,
    successMessage: (email) => `Usuário ${email} recusado com sucesso.`,
  },
};

interface AccessDeniedViewProps {
  message: string;
  linkHref: string;
  linkLabel: string;
  linkClassName: string;
}

function AccessDeniedView({
  message,
  linkHref,
  linkLabel,
  linkClassName,
}: AccessDeniedViewProps) {
  return (
    <PageShell>
      <TopBar subtitle="Painel do Admin" />
      <main id="conteudo-principal" className="main-center" tabIndex={-1}>
        <section className="card auth-card" aria-labelledby="access-denied-title">
          <h1 id="access-denied-title" className="panel-title">
            Acesso negado
          </h1>
          <p className="panel-text">{message}</p>
          <div className="panel-actions">
            <Link href={linkHref} className={linkClassName}>
              {linkLabel}
            </Link>
          </div>
        </section>
      </main>
    </PageShell>
  );
}

export function AdminPanel() {
  const [currentUser, setCurrentUser] = useState<AuthenticatedUser | null>(null);
  const [checkingSession, setCheckingSession] = useState<boolean>(true);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loadingUsers, setLoadingUsers] = useState<boolean>(false);
  const [busyUserId, setBusyUserId] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [feedbackMessage, setFeedbackMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchCurrentUser()
      .then((user) => {
        if (!active) return;
        setCurrentUser(user);
        if (user?.role === "admin") {
          setLoadingUsers(true);
          return fetchAdminUsers()
            .then((list) => {
              if (active) {
                setUsers(list);
              }
            })
            .catch((err) => {
              if (active) {
                setErrorMessage(
                  err instanceof ApiError
                    ? err.message
                    : "Não foi possível carregar a lista de Usuários.",
                );
              }
            })
            .finally(() => {
              if (active) {
                setLoadingUsers(false);
              }
            });
        }
      })
      .catch(() => {
        if (active) {
          setCurrentUser(null);
        }
      })
      .finally(() => {
        if (active) {
          setCheckingSession(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  async function handleUserAction(target: AdminUser, action: AdminUserAction) {
    const config = ACTION_CONFIG[action];
    setErrorMessage(null);
    setFeedbackMessage(null);
    setBusyUserId(target.id);
    try {
      const updated = await config.execute(target.id);
      setUsers((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setFeedbackMessage(config.successMessage(updated.email));
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : "Erro de comunicação com o servidor. Tente novamente.",
      );
    } finally {
      setBusyUserId(null);
    }
  }

  if (checkingSession) {
    return (
      <PageShell>
        <main id="conteudo-principal" className="main-center" tabIndex={-1}>
          <p className="loading-state" aria-live="polite">
            Verificando sessão...
          </p>
        </main>
      </PageShell>
    );
  }

  if (!currentUser) {
    return (
      <AccessDeniedView
        message="Esta área é restrita a Admin. Faça login como Admin para continuar."
        linkHref="/login"
        linkLabel="Fazer login"
        linkClassName="btn btn-primary"
      />
    );
  }

  if (currentUser.role !== "admin") {
    return (
      <AccessDeniedView
        message="Acesso restrito a Admin. Seu perfil atual não possui permissão para gerenciar Usuários."
        linkHref="/"
        linkLabel="Voltar ao painel"
        linkClassName="btn btn-secondary"
      />
    );
  }

  return (
    <PageShell>
      <TopBar subtitle="Administração de Usuários">
        <div className="user-controls">
          <span className="user-email">{currentUser.email}</span>
          <span className="badge badge-admin">Admin</span>
          <Link href="/" className="btn btn-secondary">
            Voltar ao painel
          </Link>
        </div>
      </TopBar>

      <main id="conteudo-principal" className="main-container" tabIndex={-1}>
        {errorMessage && (
          <div role="alert" className="alert alert-error">
            {errorMessage}
          </div>
        )}

        {feedbackMessage && (
          <div role="status" className="alert alert-success">
            {feedbackMessage}
          </div>
        )}

        <section className="card" aria-labelledby="admin-panel-title">
          <div className="section-header">
            <h1 id="admin-panel-title" className="panel-title">
              Painel do Admin
            </h1>
            <p className="panel-text">
              Aprove ou recuse Usuários cadastrados para gerenciar o acesso ao sistema.
            </p>
          </div>

          {loadingUsers ? (
            <p className="loading-state" aria-live="polite">
              Carregando Usuários...
            </p>
          ) : users.length === 0 ? (
            <div className="empty-state" aria-live="polite">
              <h2 className="empty-state-title">Nenhum usuário cadastrado</h2>
              <p className="panel-text">
                Quando alguém solicitar acesso, o cadastro aparecerá aqui para aprovação ou
                recusa.
              </p>
            </div>
          ) : (
            <div className="table-wrapper">
              <table className="users-table">
                <caption className="sr-only">Usuários cadastrados no sistema</caption>
                <thead>
                  <tr>
                    <th scope="col">E-mail</th>
                    <th scope="col">Perfil</th>
                    <th scope="col">Status</th>
                    <th scope="col">Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((item) => {
                    const meta = STATUS_META[item.status];
                    const isSelf = item.id === currentUser.id;
                    const isBusy = busyUserId === item.id;
                    return (
                      <tr key={item.id}>
                        <td id={`user-email-${item.id}`}>{item.email}</td>
                        <td>
                          <span className={item.role === "admin" ? "badge badge-admin" : "badge"}>
                            {item.role === "admin" ? "Admin" : "Usuário"}
                          </span>
                        </td>
                        <td>
                          <span className={meta.className}>{meta.label}</span>
                        </td>
                        <td>
                          <div className="row-actions">
                            {isSelf ? (
                              <span className="muted-action">—</span>
                            ) : (
                              <>
                                {(item.status === "pending" || item.status === "rejected") && (
                                  <button
                                    type="button"
                                    className="btn btn-primary btn-sm"
                                    disabled={isBusy}
                                    aria-describedby={`user-email-${item.id}`}
                                    onClick={() => handleUserAction(item, "approve")}
                                  >
                                    Aprovar
                                  </button>
                                )}
                                {(item.status === "pending" || item.status === "approved") && (
                                  <button
                                    type="button"
                                    className="btn btn-danger btn-sm"
                                    disabled={isBusy}
                                    aria-describedby={`user-email-${item.id}`}
                                    onClick={() => handleUserAction(item, "reject")}
                                  >
                                    Recusar
                                  </button>
                                )}
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </PageShell>
  );
}
