"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  ApiError,
  INVALID_RESET_TOKEN_MESSAGE,
  RESET_PASSWORD_SUCCESS_MESSAGE,
  confirmPasswordReset,
  validateResetPasswordToken,
} from "@/lib/auth-api";
import { PageShell } from "./PageShell";
import { TopBar } from "./TopBar";

const MISSING_TOKEN_ERROR =
  "Link de redefinição ausente ou inválido. Solicite um novo link de recuperação.";

type ResetPhase = "validating" | "invalid" | "valid" | "success";

interface ResetPasswordFormProps {
  token?: string | null;
}

function getUtf8ByteLength(value: string): number {
  return new TextEncoder().encode(value).length;
}

function getPasswordValidationError(password: string): string | null {
  const byteLength = getUtf8ByteLength(password);
  if (byteLength < 8) {
    return "A senha deve ter pelo menos 8 bytes UTF-8.";
  }
  if (byteLength > 72) {
    return "A senha não pode exceder 72 bytes UTF-8.";
  }
  return null;
}

export function ResetPasswordForm({ token }: ResetPasswordFormProps) {
  const router = useRouter();
  const normalizedToken = (token ?? "").trim();

  const [phase, setPhase] = useState<ResetPhase>(normalizedToken ? "validating" : "invalid");
  const [tokenError, setTokenError] = useState<string | null>(
    normalizedToken ? null : MISSING_TOKEN_ERROR,
  );
  const [password, setPassword] = useState<string>("");
  const [passwordConfirmation, setPasswordConfirmation] = useState<string>("");
  const passwordRef = useRef<HTMLInputElement>(null);
  const passwordConfirmationRef = useRef<HTMLInputElement>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!normalizedToken) {
      setPhase("invalid");
      setTokenError(MISSING_TOKEN_ERROR);
      return;
    }

    let active = true;
    setPhase("validating");
    setTokenError(null);

    validateResetPasswordToken(normalizedToken)
      .then((result) => {
        if (!active) {
          return;
        }
        if (result.valid) {
          setPhase("valid");
        } else {
          setTokenError(INVALID_RESET_TOKEN_MESSAGE);
          setPhase("invalid");
        }
      })
      .catch((err) => {
        if (!active) {
          return;
        }
        setTokenError(err instanceof ApiError ? err.message : INVALID_RESET_TOKEN_MESSAGE);
        setPhase("invalid");
      });

    return () => {
      active = false;
    };
  }, [normalizedToken]);

  const livePasswordError = password.length > 0 ? getPasswordValidationError(password) : null;
  const passwordMismatch =
    passwordConfirmation.length > 0 && password !== passwordConfirmation;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    const passwordError = getPasswordValidationError(password);
    if (passwordError) {
      setFormError(passwordError);
      passwordRef.current?.focus();
      return;
    }

    if (password !== passwordConfirmation) {
      setFormError("As senhas não coincidem.");
      passwordConfirmationRef.current?.focus();
      return;
    }

    setSubmitting(true);
    try {
      const result = await confirmPasswordReset(
        normalizedToken,
        password,
        passwordConfirmation,
      );
      setSuccessMessage(result.message || RESET_PASSWORD_SUCCESS_MESSAGE);
      setPassword("");
      setPasswordConfirmation("");
      setPhase("success");
      router.push("/login?reset=success");
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) {
        setTokenError(err.message);
        setPhase("invalid");
      } else {
        setFormError(
          err instanceof ApiError
            ? err.message
            : "Erro de comunicação com o servidor. Tente novamente.",
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <PageShell>
      <TopBar subtitle="Monitoramento inteligente de editais do SIGEPE" />

      <main id="conteudo-principal" className="main-center" tabIndex={-1}>
        <section className="card auth-card" aria-labelledby="reset-title">
          <div className="auth-header">
            <h1 id="reset-title">Redefinir senha</h1>
            <p>
              {phase === "valid"
                ? "Crie uma nova senha para voltar a acessar o sistema."
                : "Validação do link de recuperação de senha."}
            </p>
          </div>

          {phase === "validating" && (
            <p className="loading-state" aria-live="polite">
              Validando link de redefinição...
            </p>
          )}

          {phase === "invalid" && (
            <>
              <div role="alert" className="alert alert-error">
                {tokenError || INVALID_RESET_TOKEN_MESSAGE}
              </div>
              <div className="form">
                <Link href="/esqueci-senha" className="btn btn-primary">
                  Solicitar novo link
                </Link>
              </div>
              <div className="auth-footer">
                <Link href="/login" className="text-link">
                  Voltar para o login
                </Link>
              </div>
            </>
          )}

          {phase === "valid" && (
            <>
              {formError && (
                <div role="alert" className="alert alert-error">
                  {formError}
                </div>
              )}

              <form className="form" onSubmit={handleSubmit} noValidate>
                <div className="field">
                  <label htmlFor="reset-password">Nova senha</label>
                  <input
                    id="reset-password"
                    name="password"
                    type="password"
                    autoComplete="new-password"
                    required
                    aria-invalid={Boolean(livePasswordError)}
                    aria-describedby={
                      livePasswordError ? "reset-password-error" : "reset-password-hint"
                    }
                    ref={passwordRef}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="De 8 a 12 caracteres"
                  />
                  {livePasswordError ? (
                    <span id="reset-password-error" className="field-error">
                      {livePasswordError}
                    </span>
                  ) : (
                    <span id="reset-password-hint" className="field-hint">
                      Use de 8 a 12 caracteres.
                    </span>
                  )}
                </div>

                <div className="field">
                  <label htmlFor="reset-password-confirmation">Confirmar nova senha</label>
                  <input
                    id="reset-password-confirmation"
                    name="passwordConfirmation"
                    type="password"
                    autoComplete="new-password"
                    required
                    aria-invalid={passwordMismatch}
                    aria-describedby={
                      passwordMismatch ? "reset-password-confirmation-error" : undefined
                    }
                    ref={passwordConfirmationRef}
                    value={passwordConfirmation}
                    onChange={(e) => setPasswordConfirmation(e.target.value)}
                    placeholder="Repita a nova senha"
                  />
                  {passwordMismatch && (
                    <span id="reset-password-confirmation-error" className="field-error">
                      As senhas não coincidem.
                    </span>
                  )}
                </div>

                <button type="submit" className="btn btn-primary" disabled={submitting}>
                  {submitting ? "Redefinindo..." : "Redefinir senha"}
                </button>
              </form>

              <div className="auth-footer">
                <Link href="/login" className="text-link">
                  Voltar para o login
                </Link>
              </div>
            </>
          )}

          {phase === "success" && (
            <>
              <div role="status" className="alert alert-success">
                {successMessage || RESET_PASSWORD_SUCCESS_MESSAGE}
              </div>
              <div className="form">
                <Link href="/login" className="btn btn-primary">
                  Ir para o login
                </Link>
              </div>
            </>
          )}
        </section>
      </main>
    </PageShell>
  );
}
