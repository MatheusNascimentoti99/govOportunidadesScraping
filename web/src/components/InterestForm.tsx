"use client";

import { useState, type FormEvent } from "react";
import {
  parseTriageTermsInput,
  type Interest,
  type InterestPayload,
} from "@/lib/interests-api";

interface InterestFormProps {
  initialInterest: Interest | null;
  saving: boolean;
  onSubmit: (payload: InterestPayload) => Promise<void>;
  onValidationError: (message: string) => void;
  onCancel: () => void;
}

export function InterestForm({
  initialInterest,
  saving,
  onSubmit,
  onValidationError,
  onCancel,
}: InterestFormProps) {
  const [title, setTitle] = useState<string>(initialInterest?.title ?? "");
  const [description, setDescription] = useState<string>(initialInterest?.description ?? "");
  const [triageTermsInput, setTriageTermsInput] = useState<string>(
    initialInterest ? initialInterest.triage_terms.join(", ") : "",
  );

  const isEditing = initialInterest !== null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedDescription = description.trim();
    if (!trimmedTitle || !trimmedDescription) {
      onValidationError("Informe título e descrição para o Interesse.");
      return;
    }

    await onSubmit({
      title: trimmedTitle,
      description: trimmedDescription,
      triage_terms: parseTriageTermsInput(triageTermsInput),
    });
  }

  return (
    <form className="form interest-form" onSubmit={handleSubmit} aria-label="Formulário de Interesse">
      <h3 className="form-title">{isEditing ? "Editar Interesse" : "Novo Interesse"}</h3>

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
          Opcional. Separe múltiplos termos por vírgula ou deixe em branco para geração automática
          ao salvar.
        </span>
      </div>

      <div className="row-actions">
        <button type="submit" className="btn btn-primary" disabled={saving}>
          {saving ? "Salvando..." : isEditing ? "Salvar alterações" : "Criar interesse"}
        </button>
        <button type="button" className="btn btn-secondary" disabled={saving} onClick={onCancel}>
          Cancelar
        </button>
      </div>
    </form>
  );
}
