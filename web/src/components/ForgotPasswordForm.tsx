"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ApiError, requestPasswordReset } from "@/lib/auth-api";
import { PageShell } from "./PageShell";
import { TopBar } from "./TopBar";

const GENERIC_SUCCESS_FALLBACK =
  "Se este e-mail estiver cadastrado, enviaremos as instruções de recuperação de senha.";

export function ForgotPasswordForm() {
  const [email, setEmail] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);
    setSubmitting(true);

    try {
      const result = await requestPasswordReset(email.trim());
      setSuccessMessage(result.message || GENERIC_SUCCESS_FALLBACK);
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : "Erro de comunicação com o servidor. Tente novamente.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <PageShell>
      <TopBar subtitle="Monitoramento inteligente de editais do SIGEPE" />

      <main id="conteudo-principal" className="main-center" tabIndex={-1}>
        <section className="card auth-card" aria-labelledby="forgot-title">
          <div className="auth-header">
            <h1 id="forgot-title">Recuperar senha</h1>
            <p>
              Informe o e-mail do seu cadastro para receber um link único de redefinição de
              senha.
            </p>
          </div>

          {errorMessage && (
            <div role="alert" className="alert alert-error">
              {errorMessage}
            </div>
          )}

          {successMessage && (
            <div role="status" className="alert alert-success">
              {successMessage}
            </div>
          )}

          <form className="form" onSubmit={handleSubmit}>
            <div className="field">
              <label htmlFor="forgot-email">E-mail</label>
              <input
                id="forgot-email"
                name="email"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="seu.email@orgao.gov.br"
              />
            </div>

            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Enviando..." : "Enviar link de recuperação"}
            </button>
          </form>

          <div className="auth-footer">
            <Link href="/login" className="text-link">
              Voltar para o login
            </Link>
          </div>
        </section>
      </main>
    </PageShell>
  );
}
