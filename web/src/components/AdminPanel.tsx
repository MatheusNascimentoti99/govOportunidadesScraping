"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  approveAdminUser,
  disableAdminUser,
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
import { TopBar } from "./TopBar";

type AdminUserAction = "approve" | "reject" | "disable";

const STATUS_META: Record<UserStatus, { label: string; className: string }> = {
  pending: { label: "Pendente", className: "status-badge status-pending" },
  active: { label: "Ativo", className: "status-badge status-active" },
  rejected: { label: "Recusado", className: "status-badge status-rejected" },
  disabled: { label: "Desativado", className: "status-badge status-disabled" },
};

const ACTION_CONFIG: Record<
  AdminUserAction,
  {
    execute: (userId: number) => Promise<AdminUser>;
    successMessage: (email: string) => string;
    fallbackError: string;
  }
> = {
  approve: {
    execute: approveAdminUser,
    successMessage: (email) => `Usuário ${email} aprovado com sucesso.`,
    fallbackError: "Não foi possível aprovar o Usuário.",
  },
  reject: {
    execute: rejectAdminUser,
    successMessage: (email) => `Cadastro de ${email} recusado com sucesso.`,
    fallbackError: "Não foi possível recusar o Usuário.",
  },
  disable: {
    execute: disableAdminUser,
    successMessage: (email) => `Usuário ${email} desativado com sucesso.`,
    fallbackError: "Não foi possível desativar o Usuário.",
  },
};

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
      setErrorMessage(err instanceof ApiError ? err.message : config.fallbackError);
    } finally {
      setBusyUserId(null);
    }
  }

  if (checkingSession) {
    return (
      <div className="page-shell">
        <main className="main-center">
          <p className="loading-state">Verificando sessão...</p>
        </main>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <div className="page-shell">
        <TopBar subtitle="Painel do Admin" />
        <main className="main-center">
          <section className="card auth-card" aria-label="Acesso restrito">
            <h1 className="panel-title">Acesso negado</h1>
            <p className="panel-text">
              Esta área é restrita a Admin. Faça login com uma conta de Admin para continuar.
            </p>
            <div className="panel-actions">
              <Link href="/login" className="btn btn-primary">
                Fazer login
              </Link>
            </div>
          </section>
        </main>
      </div>
    );
  }

  if (currentUser.role !== "admin") {
    return (
      <div className="page-shell">
        <TopBar subtitle="Painel do Admin" />
        <main className="main-center">
          <section className="card auth-card" aria-label="Acesso restrito">
            <h1 className="panel-title">Acesso negado</h1>
            <p className="panel-text">
              Acesso restrito a Admin. Seu perfil atual não possui permissão para gerenciar
              Usuários.
            </p>
            <div className="panel-actions">
              <Link href="/" className="btn btn-secondary">
                Voltar ao painel
              </Link>
            </div>
          </section>
        </main>
      </div>
    );
  }

  return (
    <div className="page-shell">
      <TopBar subtitle="Administração de Usuários">
        <div className="user-controls">
          <span className="user-email">{currentUser.email}</span>
          <span className="badge badge-admin">Admin</span>
          <Link href="/" className="btn btn-secondary">
            Voltar ao painel
          </Link>
        </div>
      </TopBar>

      <main className="main-container">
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

        <section className="card" aria-label="Gestão de Usuários">
          <div className="section-header">
            <h1 className="panel-title">Painel do Admin</h1>
            <p className="panel-text">
              Aprove ou recuse cadastros pendentes e gerencie o acesso dos Usuários cadastrados.
            </p>
          </div>

          {loadingUsers ? (
            <p className="loading-state">Carregando Usuários...</p>
          ) : users.length === 0 ? (
            <p className="panel-text">Nenhum Usuário cadastrado no momento.</p>
          ) : (
            <div className="table-wrapper">
              <table className="users-table">
                <thead>
                  <tr>
                    <th>E-mail</th>
                    <th>Perfil</th>
                    <th>Status</th>
                    <th>Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((item) => {
                    const meta = STATUS_META[item.status];
                    const isSelf = item.id === currentUser.id;
                    const isBusy = busyUserId === item.id;
                    return (
                      <tr key={item.id}>
                        <td>{item.email}</td>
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
                            {item.status === "pending" && (
                              <>
                                <button
                                  type="button"
                                  className="btn btn-primary btn-sm"
                                  disabled={isBusy}
                                  onClick={() => handleUserAction(item, "approve")}
                                >
                                  Aprovar
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-danger btn-sm"
                                  disabled={isBusy}
                                  onClick={() => handleUserAction(item, "reject")}
                                >
                                  Recusar
                                </button>
                              </>
                            )}
                            {item.status === "active" && !isSelf && (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                disabled={isBusy}
                                onClick={() => handleUserAction(item, "disable")}
                              >
                                Desativar
                              </button>
                            )}
                            {((item.status !== "pending" && item.status !== "active") || isSelf) && (
                              <span className="muted-action">—</span>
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
    </div>
  );
}
