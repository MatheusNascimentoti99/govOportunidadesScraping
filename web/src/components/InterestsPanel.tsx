"use client";

import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/auth-api";
import {
  createInterest,
  deleteInterest,
  fetchInterests,
  parseTriageTermsInput,
  pauseInterest,
  reactivateInterest,
  updateInterest,
  type Interest,
  type InterestStatus,
} from "@/lib/interests-api";

type InterestStatusAction = "pause" | "reactivate";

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

export function InterestsPanel() {
  const [interests, setInterests] = useState<Interest[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [feedbackMessage, setFeedbackMessage] = useState<string | null>(null);

  const [formOpen, setFormOpen] = useState<boolean>(false);
  const [editingInterestId, setEditingInterestId] = useState<number | null>(null);
  const [title, setTitle] = useState<string>("");
  const [description, setDescription] = useState<string>("");
  const [triageTermsInput, setTriageTermsInput] = useState<string>("");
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
          setErrorMessage(
            err instanceof ApiError ? err.message : "Não foi possível carregar seus Interesses.",
          );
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
    setEditingInterestId(null);
    setTitle("");
    setDescription("");
    setTriageTermsInput("");
    setFormOpen(true);
  }

  function openEditForm(item: Interest) {
    setErrorMessage(null);
    setFeedbackMessage(null);
    setEditingInterestId(item.id);
    setTitle(item.title);
    setDescription(item.description);
    setTriageTermsInput(item.triage_terms.join(", "));
    setFormOpen(true);
  }

  function closeForm() {
    setFormOpen(false);
    setEditingInterestId(null);
    setTitle("");
    setDescription("");
    setTriageTermsInput("");
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedDescription = description.trim();
    if (!trimmedTitle || !trimmedDescription) {
      setErrorMessage("Informe título e descrição para o Interesse.");
      return;
    }

    const payload = {
      title: trimmedTitle,
      description: trimmedDescription,
      triage_terms: parseTriageTermsInput(triageTermsInput),
    };

    setErrorMessage(null);
    setFeedbackMessage(null);
    setSaving(true);
    try {
      if (editingInterestId !== null) {
        const updated = await updateInterest(editingInterestId, payload);
        setInterests((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
        setFeedbackMessage(`Interesse "${updated.title}" atualizado com sucesso.`);
      } else {
        const created = await createInterest(payload);
        setInterests((prev) => [created, ...prev]);
        setFeedbackMessage(`Interesse "${created.title}" criado com sucesso.`);
      }
      closeForm();
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : "Erro de comunicação com o servidor. Tente novamente.",
      );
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
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : "Erro de comunicação com o servidor. Tente novamente.",
      );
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
      if (editingInterestId === item.id) {
        closeForm();
      }
      setConfirmDeleteId(null);
      setFeedbackMessage(`Interesse "${item.title}" excluído com sucesso.`);
    } catch (err) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : "Erro de comunicação com o servidor. Tente novamente.",
      );
    } finally {
      setBusyInterestId(null);
    }
  }

  return (
    <section className="card" aria-label="Gestão de Interesses">
      <div className="section-header-row">
        <div>
          <h2 className="panel-title">Seus Interesses</h2>
          <p className="panel-text">
            Gerencie seus tópicos de pesquisa, descrições em linguagem natural e termos de
            triagem para receber Notificações relevantes.
          </p>
        </div>
        {!formOpen && (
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
        <form className="form interest-form" onSubmit={handleSubmit} aria-label="Formulário de Interesse">
          <h3 className="form-title">
            {editingInterestId !== null ? "Editar Interesse" : "Novo Interesse"}
          </h3>

          <div className="field">
            <label htmlFor="interest-title">Título</label>
            <input
              id="interest-title"
              name="title"
              type="text"
              maxLength={120}
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Ex.: Inteligência Artificial no Setor Público"
            />
          </div>

          <div className="field">
            <label htmlFor="interest-description">Descrição do critério de relevância</label>
            <textarea
              id="interest-description"
              name="description"
              rows={4}
              maxLength={4000}
              required
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Descreva em linguagem natural que tipo de Edital você considera relevante."
            />
          </div>

          <div className="field">
            <label htmlFor="interest-triage-terms">Termos de triagem (opcional)</label>
            <input
              id="interest-triage-terms"
              name="triageTerms"
              type="text"
              value={triageTermsInput}
              onChange={(e) => setTriageTermsInput(e.target.value)}
              placeholder="Ex.: ciência de dados, inteligência artificial, python"
            />
            <span className="field-hint">
              Opcional. Separe múltiplos termos por vírgula ou deixe em branco.
            </span>
          </div>

          <div className="row-actions">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving
                ? "Salvando..."
                : editingInterestId !== null
                  ? "Salvar alterações"
                  : "Criar interesse"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={saving}
              onClick={closeForm}
            >
              Cancelar
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <p className="loading-state">Carregando seus Interesses...</p>
      ) : interests.length === 0 ? (
        <p className="panel-text">
          Nenhum Interesse cadastrado ainda. Clique em &ldquo;Novo interesse&rdquo; para começar.
        </p>
      ) : (
        <div className="interests-list">
          {interests.map((item) => {
            const meta = INTEREST_STATUS_META[item.status];
            const isBusy = busyInterestId === item.id;
            const nextStatusAction: InterestStatusAction =
              item.status === "active" ? "pause" : "reactivate";
            return (
              <article key={item.id} className="interest-card">
                <div className="interest-card-header">
                  <h3 className="interest-title">{item.title}</h3>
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
                    onClick={() => openEditForm(item)}
                  >
                    Editar
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isBusy}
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
                        onClick={() => handleDeleteInterest(item)}
                      >
                        Confirmar exclusão
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={isBusy}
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
