import Link from "next/link";
import type { AuthenticatedUser } from "@/lib/auth-api";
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
  return (
    <div className="page-shell">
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
              <div className="panel-actions">
                <Link href="/admin" className="btn btn-primary">
                  Abrir painel do Admin
                </Link>
              </div>
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
