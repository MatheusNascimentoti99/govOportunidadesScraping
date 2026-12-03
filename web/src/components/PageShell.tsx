import type { ReactNode } from "react";
import { SiteFooter } from "./SiteFooter";
import { SkipLink } from "./SkipLink";

interface PageShellProps {
  children: ReactNode;
}

/**
 * Estrutura comum das telas. Garante o atalho de salto, o marco `main` único
 * com foco programável e o rodapé com ajuda e canal de feedback.
 */
export function PageShell({ children }: PageShellProps) {
  return (
    <div className="page-shell">
      <SkipLink />
      {children}
      <SiteFooter />
    </div>
  );
}
