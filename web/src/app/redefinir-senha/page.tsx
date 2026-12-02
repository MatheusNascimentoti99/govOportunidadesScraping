import { ResetPasswordForm } from "@/components/ResetPasswordForm";

interface RedefinirSenhaPageProps {
  searchParams: Promise<{ token?: string | string[] }>;
}

export default async function RedefinirSenhaPage({ searchParams }: RedefinirSenhaPageProps) {
  const resolved = await searchParams;
  const rawToken = Array.isArray(resolved.token) ? resolved.token[0] : resolved.token;
  return <ResetPasswordForm token={rawToken ?? null} />;
}
