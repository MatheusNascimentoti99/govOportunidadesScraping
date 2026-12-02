import { apiRequest } from "./auth-api";

export type InterestStatus = "active" | "paused";

export interface Interest {
  id: number;
  title: string;
  description: string;
  triage_terms: string[];
  status: InterestStatus;
  created_at: string;
  updated_at: string;
}

export interface InterestPayload {
  title: string;
  description: string;
  triage_terms: string[];
}

export interface InterestsListResponse {
  interests: Interest[];
  total: number;
}

export function parseTriageTermsInput(raw: string): string[] {
  const seen = new Set<string>();
  const terms: string[] = [];
  for (const part of raw.split(",")) {
    const trimmed = part.trim();
    if (!trimmed) continue;
    const key = trimmed.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    terms.push(trimmed);
  }
  return terms;
}

export async function fetchInterests(): Promise<Interest[]> {
  const response = await apiRequest(
    "/api/interests",
    { method: "GET" },
    "Não foi possível carregar seus Interesses.",
  );
  const data = (await response.json()) as InterestsListResponse;
  return data.interests;
}

export async function createInterest(payload: InterestPayload): Promise<Interest> {
  const response = await apiRequest(
    "/api/interests",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    "Não foi possível criar o Interesse.",
  );
  return (await response.json()) as Interest;
}

export async function updateInterest(
  interestId: number,
  payload: InterestPayload,
): Promise<Interest> {
  const response = await apiRequest(
    `/api/interests/${interestId}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    "Não foi possível atualizar o Interesse.",
  );
  return (await response.json()) as Interest;
}

async function postInterestStatusAction(
  interestId: number,
  action: "pause" | "reactivate",
  fallbackError: string,
): Promise<Interest> {
  const response = await apiRequest(
    `/api/interests/${interestId}/${action}`,
    { method: "POST" },
    fallbackError,
  );
  return (await response.json()) as Interest;
}

export function pauseInterest(interestId: number): Promise<Interest> {
  return postInterestStatusAction(interestId, "pause", "Não foi possível pausar o Interesse.");
}

export function reactivateInterest(interestId: number): Promise<Interest> {
  return postInterestStatusAction(
    interestId,
    "reactivate",
    "Não foi possível reativar o Interesse.",
  );
}

export async function deleteInterest(interestId: number): Promise<void> {
  await apiRequest(
    `/api/interests/${interestId}`,
    { method: "DELETE" },
    "Não foi possível excluir o Interesse.",
  );
}
