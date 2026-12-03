"use client";

import { useRef, useState, type FormEvent } from "react";
import {
  parseTriageTermsInput,
  type Interest,
  type InterestPayload,
} from "@/lib/interests-api";

interface InterestFormProps {
  initialInterest: Interest | null;
  saving: boolean;
  onSubmit: (payload: InterestPayload) => Promise<void>;
  onCancel: () => void;
}

interface InterestFormErrors {
  title?: string;
  description?: string;
}

export function InterestForm({
  initialInterest,
  saving,
  onSubmit,
  onCancel,
}: InterestFormProps) {
  const [title, setTitle] = useState<string>(initialInterest?.title ?? "");
  const [description, setDescription] = useState<string>(initialInterest?.description ?? "");
  const [triageTermsInput, setTriageTermsInput] = useState<string>(
    initialInterest ? initialInterest.triage_terms.join(", ") : "",
  );
  const [errors, setErrors] = useState<InterestFormErrors>({});
  const titleRef = useRef<HTMLInputElement>(null);
  const descriptionRef = useRef<HTMLTextAreaElement>(null);

  const isEditing = initialInterest !== null;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedDescription = description.trim();

    const nextErrors: InterestFormErrors = {};
    if (!trimmedTitle) {
      nextErrors.title = "Informe um título para o interesse.";
    }
    if (!trimmedDescription) {
      nextErrors.description = "Descreva o que torna um edital relevante para você.";
    }

    setErrors(nextErrors);

    if (nextErrors.title || nextErrors.description) {
      if (nextErrors.title) {
        titleRef.current?.focus();
      } else {
        descriptionRef.current?.focus();
      }
      return;
    }

    await onSubmit({
      title: trimmedTitle,
      description: trimmedDescription,
      triage_terms: parseTriageTermsInput(triageTermsInput),
    });
  }

  return (
    <form
      className="form interest-form"
      onSubmit={handleSubmit}
      aria-label="Formulário de Interesse"
      aria-busy={saving}
      noValidate
    >
      <h3 className="form-title">{isEditing ? "Editar Interesse" : "Novo Interesse"}</h3>

      <div className="field">
        <label htmlFor="interest-title">Título</label>
        <input
          id="interest-title"
          name="title"
          type="text"
          maxLength={120}
          required
          aria-required="true"
          aria-invalid={Boolean(errors.title)}
          aria-describedby={errors.title ? "interest-title-error" : undefined}
          ref={titleRef}
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
            if (errors.title) {
              setErrors((current) => ({ ...current, title: undefined }));
            }
          }}
          placeholder="Ex.: Inteligência Artificial no Setor Público"
        />
        {errors.title ? (
          <span id="interest-title-error" className="field-error">
            {errors.title}
          </span>
        ) : (
          <span className="field-hint">Máximo de 120 caracteres.</span>
        )}
      </div>

      <div className="field">
        <label htmlFor="interest-description">Descrição do critério de relevância</label>
        <textarea
          id="interest-description"
          name="description"
          rows={4}
          maxLength={4000}
          required
          aria-required="true"
          aria-invalid={Boolean(errors.description)}
          aria-describedby={
            errors.description ? "interest-description-error" : "interest-description-hint"
          }
          ref={descriptionRef}
          value={description}
          onChange={(e) => {
            setDescription(e.target.value);
            if (errors.description) {
              setErrors((current) => ({ ...current, description: undefined }));
            }
          }}
          placeholder="Descreva em linguagem natural que tipo de Edital você considera relevante."
        />
        {errors.description ? (
          <span id="interest-description-error" className="field-error">
            {errors.description}
          </span>
        ) : (
          <span id="interest-description-hint" className="field-hint">
            Explique em linguagem natural quais editais são relevantes. Máximo de 4.000
            caracteres.
          </span>
        )}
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

      <div className="form-actions">
        <button type="button" className="btn btn-secondary" disabled={saving} onClick={onCancel}>
          Cancelar
        </button>
        <button type="submit" className="btn btn-primary" disabled={saving}>
          {saving ? "Salvando..." : isEditing ? "Salvar alterações" : "Criar interesse"}
        </button>
      </div>
    </form>
  );
}
