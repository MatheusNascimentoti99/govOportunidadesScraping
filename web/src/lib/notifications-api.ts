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

export interface SentNotificationsListResponse {
  notifications: SentNotification[];
  total: number;
}

export async function fetchSentNotifications(): Promise<SentNotificationsListResponse> {
  const response = await apiRequest(
    "/api/notifications",
    { method: "GET" },
    "Não foi possível carregar as notificações enviadas.",
  );
  return (await response.json()) as SentNotificationsListResponse;
}
