"use client";

import { useEffect, useState } from "react";
import { ApiError } from "@/lib/auth-api";
import {
  createInterest,
  deleteInterest,
  fetchInterests,
  pauseInterest,
  reactivateInterest,
  updateInterest,
  type Interest,
  type InterestPayload,
  type InterestStatus,
} from "@/lib/interests-api";
import { InterestForm } from "./InterestForm";

interface InterestsPanelProps {
  /**
   * Callback opcional acionado após uma mutação bem-sucedida (criar, editar,
   * pausar, reativar ou excluir) para que o painel de histórico de Editais
   * enviados possa refazer a busca.
   */
  onMutated?: () => void;
}

type InterestStatusAction = "pause" | "reactivate";
type FormMode = { mode: "closed" } | { mode: "create" } | { mode: "edit"; interest: Interest };

const DEFAULT_COMM_ERROR = "Erro de comunicação com o servidor. Tente novamente.";

const INTEREST_STATUS_META: Record<InterestStatus, { label: string; className: string }> = {
  active: { label: "Ativo", className: "status-badge status-approved" },
  paused: { label: "Pausado", className: "status-badge status-pending" },
};

const STATUS_ACTION_CONFIG: Record<
  InterestStatusAction,
  {
    execute: (interestId: number) => Promise<Interest>;
    successMessage: (title: string) => string;
  }
> = {
  pause: {
    execute: pauseInterest,
    successMessage: (interestTitle) => `Interesse "${interestTitle}" pausado com sucesso.`,
  },
  reactivate: {
    execute: reactivateInterest,
    successMessage: (interestTitle) => `Interesse "${interestTitle}" reativado com sucesso.`,
  },
};

function getErrorMessage(err: unknown, fallback = DEFAULT_COMM_ERROR): string {
  return err instanceof ApiError ? err.message : fallback;
}

export function InterestsPanel({ onMutated }: InterestsPanelProps) {
  const [interests, setInterests] = useState<Interest[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [feedbackMessage, setFeedbackMessage] = useState<string | null>(null);

  const [formState, setFormState] = useState<FormMode>({ mode: "closed" });
  const [saving, setSaving] = useState<boolean>(false);
  const [busyInterestId, setBusyInterestId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    fetchInterests()
      .then((list) => {
        if (active) {
          setInterests(list);
        }
      })
      .catch((err) => {
        if (active) {
          setErrorMessage(getErrorMessage(err, "Não foi possível carregar seus Interesses."));
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  function openCreateForm() {
    setErrorMessage(null);
    setFeedbackMessage(null);
    setConfirmDeleteId(null);
    setFormState({ mode: "create" });
  }

  function openEditForm(item: Interest) {
    setErrorMessage(null);
    setFeedbackMessage(null);
    setConfirmDeleteId(null);
    setFormState({ mode: "edit", interest: item });
  }

  function closeForm() {
    setFormState({ mode: "closed" });
  }

  async function handleFormSubmit(payload: InterestPayload) {
    setErrorMessage(null);
    setFeedbackMessage(null);
    setSaving(true);
    try {
      if (formState.mode === "edit") {
        const updated = await updateInterest(formState.interest.id, payload);
        setInterests((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
        setFeedbackMessage(`Interesse "${updated.title}" atualizado com sucesso.`);
      } else {
        const created = await createInterest(payload);
        setInterests((prev) => [created, ...prev]);
        setFeedbackMessage(`Interesse "${created.title}" criado com sucesso.`);
      }
      onMutated?.();
      closeForm();
    } catch (err) {
      setErrorMessage(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  async function handleStatusAction(item: Interest, action: InterestStatusAction) {
    const config = STATUS_ACTION_CONFIG[action];
    setErrorMessage(null);
    setFeedbackMessage(null);
    setConfirmDeleteId(null);
    setBusyInterestId(item.id);
    try {
      const updated = await config.execute(item.id);
      setInterests((prev) => prev.map((entry) => (entry.id === updated.id ? updated : entry)));
      setFeedbackMessage(config.successMessage(updated.title));
      onMutated?.();
    } catch (err) {
      setErrorMessage(getErrorMessage(err));
    } finally {
      setBusyInterestId(null);
    }
  }

  async function handleDeleteInterest(item: Interest) {
    setErrorMessage(null);
    setFeedbackMessage(null);
    setBusyInterestId(item.id);
    try {
      await deleteInterest(item.id);
      setInterests((prev) => prev.filter((entry) => entry.id !== item.id));
      if (formState.mode === "edit" && formState.interest.id === item.id) {
        closeForm();
      }
      setConfirmDeleteId(null);
      setFeedbackMessage(`Interesse "${item.title}" excluído com sucesso.`);
      onMutated?.();
    } catch (err) {
      setErrorMessage(getErrorMessage(err));
    } finally {
      setBusyInterestId(null);
    }
  }

  const formOpen = formState.mode !== "closed";

  return (
    <section className="card" aria-labelledby="interests-title">
      <div className="section-header-row">
        <div>
          <h2 id="interests-title" className="panel-title">
            Seus Interesses
          </h2>
          <p className="panel-text">
            Gerencie seus tópicos de pesquisa, descrições em linguagem natural e termos de
            triagem para receber Notificações relevantes.
          </p>
        </div>
        {!formOpen && interests.length > 0 && (
          <button type="button" className="btn btn-primary" onClick={openCreateForm}>
            Novo interesse
          </button>
        )}
      </div>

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

      {formOpen && (
        <InterestForm
          key={formState.mode === "edit" ? `edit-${formState.interest.id}` : "create"}
          initialInterest={formState.mode === "edit" ? formState.interest : null}
          saving={saving}
          onSubmit={handleFormSubmit}
          onCancel={closeForm}
        />
      )}

      {loading ? (
        <p className="loading-state" aria-live="polite">
          Carregando seus Interesses...
        </p>
      ) : interests.length === 0 ? (
        !formOpen && (
          <div className="empty-state" aria-live="polite">
            <h3 className="empty-state-title">Nenhum interesse cadastrado</h3>
            <p className="panel-text">
              Os interesses definem quais editais você quer receber. Crie o primeiro para
              começar a receber notificações.
            </p>
            <button type="button" className="btn btn-primary" onClick={openCreateForm}>
              Criar meu primeiro interesse
            </button>
          </div>
        )
      ) : (
        <div className="interests-list">
          {interests.map((item) => {
            const meta = INTEREST_STATUS_META[item.status];
            const isBusy = saving || busyInterestId === item.id;
            const nextStatusAction: InterestStatusAction =
              item.status === "active" ? "pause" : "reactivate";
            return (
              <article key={item.id} className="interest-card">
                <div className="interest-card-header">
                  <h3 id={`interest-title-${item.id}`} className="interest-title">
                    {item.title}
                  </h3>
                  <span className={meta.className}>{meta.label}</span>
                </div>
                <p className="interest-description">{item.description}</p>
                <div className="interest-terms">
                  {item.triage_terms.length > 0 ? (
                    item.triage_terms.map((term) => (
                      <span key={term} className="term-chip">
                        {term}
                      </span>
                    ))
                  ) : (
                    <span className="muted-action">Nenhum termo de triagem informado.</span>
                  )}
                </div>
                <div className="row-actions interest-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isBusy}
                    aria-describedby={`interest-title-${item.id}`}
                    onClick={() => openEditForm(item)}
                  >
                    Editar
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isBusy}
                    aria-describedby={`interest-title-${item.id}`}
                    onClick={() => handleStatusAction(item, nextStatusAction)}
                  >
                    {item.status === "active" ? "Pausar" : "Reativar"}
                  </button>
                  {confirmDeleteId === item.id ? (
                    <>
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={isBusy}
                        aria-describedby={`interest-title-${item.id}`}
                        onClick={() => handleDeleteInterest(item)}
                      >
                        Confirmar exclusão
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={isBusy}
                        aria-describedby={`interest-title-${item.id}`}
                        onClick={() => setConfirmDeleteId(null)}
                      >
                        Cancelar
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={isBusy}
                      aria-describedby={`interest-title-${item.id}`}
                      onClick={() => setConfirmDeleteId(item.id)}
                    >
                      Excluir
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
