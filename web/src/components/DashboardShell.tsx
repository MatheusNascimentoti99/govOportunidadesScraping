import Link from "next/link";
import { useState } from "react";
import type { AuthenticatedUser } from "@/lib/auth-api";
import { InterestsPanel } from "./InterestsPanel";
import { PageShell } from "./PageShell";
import { SentNotificationsPanel } from "./SentNotificationsPanel";
import { TopBar } from "./TopBar";

interface DashboardShellProps {
  user: AuthenticatedUser;
  submitting: boolean;
  errorMessage: string | null;
  onLogout: () => void;
}

export function DashboardShell({
  user,
  submitting,
  errorMessage,
  onLogout,
}: DashboardShellProps) {
  const [notificationsRefreshKey, setNotificationsRefreshKey] = useState<number>(0);

  return (
    <PageShell>
      <TopBar subtitle="Monitoramento inteligente de editais">
        <div className="user-controls">
          <span className="user-email">{user.email}</span>
          <span className={user.role === "admin" ? "badge badge-admin" : "badge"}>
            {user.role === "admin" ? "Admin" : "Usuário"}
          </span>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onLogout}
            disabled={submitting}
          >
            {submitting ? "Saindo..." : "Sair"}
          </button>
        </div>
      </TopBar>

      <main id="conteudo-principal" className="main-container" tabIndex={-1}>
        {errorMessage && (
          <div role="alert" className="alert alert-error">
            {errorMessage}
          </div>
        )}

        <div className="card">
          <h1 className="panel-title">Painel do Usuário</h1>
          <p className="panel-text">
            Sua sessão está ativa. Acompanhe abaixo os interesses monitorados e os recursos
            disponíveis para o seu perfil.
          </p>
        </div>

        <div className="dashboard-stack">
          <InterestsPanel onMutated={() => setNotificationsRefreshKey((key) => key + 1)} />
          <SentNotificationsPanel refreshKey={notificationsRefreshKey} />

          {user.role === "admin" && (
            <section className="card" aria-labelledby="admin-shortcut-title">
              <h2 id="admin-shortcut-title" className="panel-title">
                Administração de Usuários
              </h2>
              <p className="panel-text">
                Como administrador, você pode aprovar ou recusar solicitações de acesso.
              </p>
              <div className="panel-actions">
                <Link href="/admin" className="btn btn-primary">
                  Gerenciar usuários
                </Link>
              </div>
            </section>
          )}
        </div>
      </main>
    </PageShell>
  );
}
