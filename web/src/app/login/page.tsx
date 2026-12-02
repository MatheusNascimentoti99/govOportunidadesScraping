import { AuthPortal } from "@/components/AuthPortal";
import { RESET_PASSWORD_SUCCESS_MESSAGE } from "@/lib/auth-api";

interface LoginPageProps {
  searchParams: Promise<{ reset?: string | string[] }>;
}

export default async function LoginPage({ searchParams }: LoginPageProps) {
  const resolved = await searchParams;
  const resetParam = Array.isArray(resolved.reset) ? resolved.reset[0] : resolved.reset;
  const initialSuccessNotice =
    resetParam === "success" ? RESET_PASSWORD_SUCCESS_MESSAGE : null;

  return <AuthPortal initialTab="login" initialSuccessNotice={initialSuccessNotice} />;
}
