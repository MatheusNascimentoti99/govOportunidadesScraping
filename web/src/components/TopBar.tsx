import type { ReactNode } from "react";

interface TopBarProps {
  subtitle: string;
  children?: ReactNode;
}

export function TopBar({ subtitle, children }: TopBarProps) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <div className="brand">
          <span className="brand-title">GovOportunidades</span>
          <span className="brand-subtitle">{subtitle}</span>
        </div>
        {children}
      </div>
    </header>
  );
}
