"use client";

import { useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  fetchCurrentUser,
  loginUser,
  logoutUser,
  registerUser,
  type AuthenticatedUser,
} from "@/lib/auth-api";

export type AuthTab = "login" | "register";

interface AuthPortalProps {
  initialTab?: AuthTab;
}

export function AuthPortal({ initialTab = "login" }: AuthPortalProps) {
  const [activeTab, setActiveTab] = useState<AuthTab>(initialTab);
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [checkingSession, setCheckingSession] = useState<boolean>(true);

  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [pendingNotice, setPendingNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchCurrentUser()
      .then((currentUser) => {
        if (active) {
          setUser(currentUser);
        }
      })
      .catch(() => {
        if (active) {
          setUser(null);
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

  function handleSwitchTab(tab: AuthTab) {
    setActiveTab(tab);
    setErrorMessage(null);
    setPendingNotice(null);
  }

  async function handleLoginSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setPendingNotice(null);
    setSubmitting(true);

    try {
      const authenticated = await loginUser(email.trim(), password);
      setUser(authenticated);
      setPassword("");
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Erro de comunicação com o servidor. Tente novamente.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRegisterSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setPendingNotice(null);
    setSubmitting(true);

    try {
      const result = await registerUser(email.trim(), password);
      setPendingNotice(
        result.message ||
          "Cadastro realizado com sucesso! Seu acesso aguarda aprovação por um Admin.",
      );
      setPassword("");
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Erro de comunicação com o servidor. Tente novamente.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleLogout() {
    setErrorMessage(null);
    setSubmitting(true);
    try {
      await logoutUser();
      setUser(null);
      setActiveTab("login");
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Não foi possível encerrar a sessão.");
      }
    } finally {
      setSubmitting(false);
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

  if (user) {
    return (
      <div className="page-shell">
        <header className="topbar">
          <div className="topbar-inner">
            <div className="brand">
              <span className="brand-title">GovOportunidades</span>
              <span className="brand-subtitle">Monitoramento inteligente de editais</span>
            </div>
            <div className="user-controls">
              <span className="user-email">{user.email}</span>
              <span className={user.role === "admin" ? "badge badge-admin" : "badge"}>
                {user.role === "admin" ? "Admin" : "Usuário"}
              </span>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={handleLogout}
                disabled={submitting}
              >
                {submitting ? "Saindo..." : "Sair"}
              </button>
            </div>
          </div>
        </header>

        <main className="main-container">
          {errorMessage && (
            <div role="alert" className="alert alert-error">
              {errorMessage}
            </div>
          )}

          <div className="card">
            <h1 className="panel-title">Painel do Usuário</h1>
            <p className="panel-text">
              Sessão ativa com proteção por cookie seguro. Utilize os módulos abaixo para
              acompanhar o monitoramento de Editais do SIGEPE.
            </p>
          </div>

          <div className="dashboard-grid">
            <section className="card">
              <h2 className="panel-title">Seus Interesses</h2>
              <p className="panel-text">
                Gerencie seus tópicos de pesquisa, descrições em linguagem natural e termos de
                triagem para receber Notificações relevantes.
              </p>
            </section>

            {user.role === "admin" && (
              <section className="card">
                <h2 className="panel-title">Administração de Usuários</h2>
                <p className="panel-text">
                  Acesso administrativo habilitado para aprovação, recusa e desativação de
                  Usuários.
                </p>
              </section>
            )}
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="page-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-title">GovOportunidades</span>
            <span className="brand-subtitle">
              Monitoramento inteligente de editais do SIGEPE
            </span>
          </div>
        </div>
      </header>

      <main className="main-center">
        <section className="card auth-card" aria-label="Acesso ao sistema">
          <div className="auth-header">
            <h1>{activeTab === "login" ? "Acessar painel" : "Solicitar cadastro"}</h1>
            <p>
              {activeTab === "login"
                ? "Entre com seu e-mail e senha para gerenciar seus Interesses."
                : "Cadastre seu e-mail e senha. O acesso é liberado após aprovação por um Admin."}
            </p>
          </div>

          <div className="tabs" role="tablist" aria-label="Modo de acesso">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "login"}
              className="tab-button"
              onClick={() => handleSwitchTab("login")}
            >
              Entrar
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "register"}
              className="tab-button"
              onClick={() => handleSwitchTab("register")}
            >
              Solicitar acesso
            </button>
          </div>

          {errorMessage && (
            <div role="alert" className="alert alert-error">
              {errorMessage}
            </div>
          )}

          {pendingNotice && (
            <div role="status" className="alert alert-pending">
              <p className="alert-title">Cadastro aguardando aprovação</p>
              <p>{pendingNotice}</p>
            </div>
          )}

          {activeTab === "register" ? (
            <form className="form" onSubmit={handleRegisterSubmit}>
              <div className="field">
                <label htmlFor="auth-email">E-mail</label>
                <input
                  id="auth-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="seu.email@orgao.gov.br"
                />
              </div>

              <div className="field">
                <label htmlFor="auth-password">Senha</label>
                <input
                  id="auth-password"
                  name="password"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Mínimo de 8 caracteres"
                />
                <span className="field-hint">Use pelo menos 8 caracteres.</span>
              </div>

              <button type="submit" className="btn btn-primary" disabled={submitting}>
                {submitting ? "Enviando..." : "Solicitar cadastro"}
              </button>
            </form>
          ) : (
            <form className="form" onSubmit={handleLoginSubmit}>
              <div className="field">
                <label htmlFor="auth-email">E-mail</label>
                <input
                  id="auth-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="seu.email@orgao.gov.br"
                />
              </div>

              <div className="field">
                <label htmlFor="auth-password">Senha</label>
                <input
                  id="auth-password"
                  name="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Sua senha"
                />
              </div>

              <button type="submit" className="btn btn-primary" disabled={submitting}>
                {submitting ? "Entrando..." : "Entrar"}
              </button>
            </form>
          )}
        </section>
      </main>
    </div>
  );
}
