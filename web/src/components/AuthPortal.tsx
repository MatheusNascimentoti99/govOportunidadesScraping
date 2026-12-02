"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  fetchCurrentUser,
  loginUser,
  logoutUser,
  registerUser,
  type AuthenticatedUser,
} from "@/lib/auth-api";
import { DashboardShell } from "./DashboardShell";
import { TopBar } from "./TopBar";

export type AuthTab = "login" | "register";

interface AuthPortalProps {
  initialTab?: AuthTab;
  initialSuccessNotice?: string | null;
}

export function AuthPortal({
  initialTab = "login",
  initialSuccessNotice = null,
}: AuthPortalProps) {
  const [activeTab, setActiveTab] = useState<AuthTab>(initialTab);
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [checkingSession, setCheckingSession] = useState<boolean>(true);

  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [passwordConfirmation, setPasswordConfirmation] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [pendingNotice, setPendingNotice] = useState<string | null>(null);
  const [successNotice, setSuccessNotice] = useState<string | null>(initialSuccessNotice);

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
    setPasswordConfirmation("");
    setErrorMessage(null);
    setPendingNotice(null);
    setSuccessNotice(null);
  }

  async function runAuthAction(action: () => Promise<void>, fallbackError: string) {
    setErrorMessage(null);
    setPendingNotice(null);
    setSuccessNotice(null);
    setSubmitting(true);
    try {
      await action();
    } catch (err) {
      setErrorMessage(err instanceof ApiError ? err.message : fallbackError);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedEmail = email.trim();

    if (activeTab === "register") {
      if (password !== passwordConfirmation) {
        setPendingNotice(null);
        setErrorMessage("As senhas não coincidem.");
        return;
      }

      await runAuthAction(async () => {
        const result = await registerUser(trimmedEmail, password, passwordConfirmation);
        setPendingNotice(
          result.message ||
            "Cadastro realizado com sucesso! Seu acesso aguarda aprovação por um Admin.",
        );
        setPassword("");
        setPasswordConfirmation("");
      }, "Erro de comunicação com o servidor. Tente novamente.");
      return;
    }

    await runAuthAction(async () => {
      const authenticated = await loginUser(trimmedEmail, password);
      setUser(authenticated);
      setPassword("");
    }, "Erro de comunicação com o servidor. Tente novamente.");
  }

  async function handleLogout() {
    await runAuthAction(async () => {
      await logoutUser();
      setUser(null);
      setActiveTab("login");
    }, "Não foi possível encerrar a sessão.");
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
      <DashboardShell
        user={user}
        submitting={submitting}
        errorMessage={errorMessage}
        onLogout={handleLogout}
      />
    );
  }

  const isRegister = activeTab === "register";
  const passwordMismatch =
    isRegister && passwordConfirmation.length > 0 && password !== passwordConfirmation;

  return (
    <div className="page-shell">
      <TopBar subtitle="Monitoramento inteligente de editais do SIGEPE" />

      <main className="main-center">
        <section className="card auth-card" aria-label="Acesso ao sistema">
          <div className="auth-header">
            <h1>{isRegister ? "Solicitar cadastro" : "Acessar painel"}</h1>
            <p>
              {isRegister
                ? "Cadastre seu e-mail e senha. O acesso é liberado após aprovação por um Admin."
                : "Entre com seu e-mail e senha para gerenciar seus Interesses."}
            </p>
          </div>

          <div className="tabs" role="tablist" aria-label="Modo de acesso">
            <button
              type="button"
              role="tab"
              aria-selected={!isRegister}
              className="tab-button"
              onClick={() => handleSwitchTab("login")}
            >
              Entrar
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={isRegister}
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

          {successNotice && (
            <div role="status" className="alert alert-success">
              {successNotice}
            </div>
          )}

          {pendingNotice && (
            <div role="status" className="alert alert-pending">
              <p className="alert-title">Cadastro aguardando aprovação</p>
              <p>{pendingNotice}</p>
            </div>
          )}

          <form className="form" onSubmit={handleFormSubmit}>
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
                autoComplete={isRegister ? "new-password" : "current-password"}
                minLength={isRegister ? 8 : undefined}
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={isRegister ? "Mínimo de 8 caracteres" : "Sua senha"}
              />
              {isRegister ? (
                <span className="field-hint">Use pelo menos 8 caracteres.</span>
              ) : (
                <div className="auth-helper-row">
                  <Link href="/esqueci-senha" className="text-link">
                    Esqueci minha senha
                  </Link>
                </div>
              )}
            </div>

            {isRegister && (
              <div className="field">
                <label htmlFor="auth-password-confirmation">Confirmar senha</label>
                <input
                  id="auth-password-confirmation"
                  name="passwordConfirmation"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  required
                  aria-invalid={passwordMismatch}
                  value={passwordConfirmation}
                  onChange={(e) => setPasswordConfirmation(e.target.value)}
                  placeholder="Repita sua senha"
                />
                {passwordMismatch && (
                  <span className="field-error">As senhas não coincidem.</span>
                )}
              </div>
            )}

            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {isRegister
                ? submitting
                  ? "Enviando..."
                  : "Solicitar cadastro"
                : submitting
                  ? "Entrando..."
                  : "Entrar"}
            </button>
          </form>
        </section>
      </main>
    </div>
  );
}
