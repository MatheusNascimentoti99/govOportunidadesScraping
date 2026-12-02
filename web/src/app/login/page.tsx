import { AuthPortal } from "@/components/AuthPortal";

interface LoginPageProps {
  searchParams: Promise<{ reset?: string | string[] }>;
}

export default async function LoginPage({ searchParams }: LoginPageProps) {
  const resolved = await searchParams;
  const resetParam = Array.isArray(resolved.reset) ? resolved.reset[0] : resolved.reset;
  const initialSuccessNotice =
    resetParam === "success"
      ? "Senha redefinida com sucesso. Faça login com sua nova senha."
      : null;

  return <AuthPortal initialTab="login" initialSuccessNotice={initialSuccessNotice} />;
}
