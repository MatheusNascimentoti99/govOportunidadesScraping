import { FEEDBACK_URL, HELP_URL } from "@/lib/support";

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-footer-inner">
        <div>
          <p className="footer-title">Precisa de ajuda?</p>
          <p className="footer-text">
            Consulte o guia de uso ou envie uma sugestão para a equipe.
          </p>
        </div>
        <ul className="footer-links">
          <li>
            <a className="text-link" href={HELP_URL} target="_blank" rel="noreferrer">
              Guia de uso<span className="sr-only"> (abre em nova aba)</span>
            </a>
          </li>
          <li>
            <a className="text-link" href={FEEDBACK_URL} target="_blank" rel="noreferrer">
              Enviar sugestão ou relatar problema
              <span className="sr-only"> (abre em nova aba)</span>
            </a>
          </li>
        </ul>
      </div>
    </footer>
  );
}
