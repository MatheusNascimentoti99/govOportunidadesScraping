import { apiRequest } from "./auth-api";
import type { InterestStatus } from "./interests-api";

export interface MatchedNotificationInterest {
  interest_id: number;
  title: string;
  status: InterestStatus;
  justification: string;
}

export interface SentNotification {
  id: number;
  edital_url: string;
  sent_at: string;
  matched_interests: MatchedNotificationInterest[];
}

export const NOTIFICATIONS_PAGE_SIZE = 20;

export interface SentNotificationsListResponse {
  notifications: SentNotification[];
  total: number;
  limit: number;
  offset: number;
}

export interface FetchSentNotificationsOptions {
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export async function fetchSentNotifications(
  options: FetchSentNotificationsOptions = {},
): Promise<SentNotificationsListResponse> {
  const limit = options.limit ?? NOTIFICATIONS_PAGE_SIZE;
  const offset = options.offset ?? 0;
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  const init: RequestInit = options.signal ? { method: "GET", signal: options.signal } : { method: "GET" };
  const response = await apiRequest(
    `/api/notifications?${params.toString()}`,
    init,
    "Não foi possível carregar as notificações enviadas.",
  );
  return (await response.json()) as SentNotificationsListResponse;
}
