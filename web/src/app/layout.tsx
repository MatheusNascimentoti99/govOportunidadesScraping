import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "GovOportunidades — Monitoramento Inteligente de Editais",
  description:
    "Sistema de monitoramento inteligente de editais governamentais do SIGEPE com avaliação semântica de relevância.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="pt-BR">
      <body>{children}</body>
    </html>
  );
}
