const SUPPORT_REPOSITORY = "https://github.com/MatheusNascimentoti99/govOportunidadesScraping";

/**
 * Público e sobrescrevível por ambiente. Mantém o canal de ajuda e o envio de
 * sugestões/problemas acessível em todas as telas, sem acoplar a interface ao
 * repositório do projeto.
 */
export const HELP_URL = process.env.NEXT_PUBLIC_HELP_URL ?? `${SUPPORT_REPOSITORY}/blob/main/README.md`;

export const FEEDBACK_URL =
  process.env.NEXT_PUBLIC_FEEDBACK_URL ?? `${SUPPORT_REPOSITORY}/issues/new`;
