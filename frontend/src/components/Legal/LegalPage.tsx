/* /privacy and /terms: the documents as plain web pages, for the store listings
   and anyone without an account. They need no sign-in. */
import { useEffect } from "react";
import { ArrowLeft } from "lucide-react";
import { Logo } from "../Logo";
import { DOC_PATHS, DOC_TITLES } from "./facts";
import type { LegalDocKind } from "./facts";
import { LegalDocument } from "./LegalDocument";
import styles from "./Legal.module.css";

export function LegalPage({ doc }: { doc: LegalDocKind }) {
  const title = DOC_TITLES[doc];
  const other: LegalDocKind = doc === "privacy" ? "terms" : "privacy";

  useEffect(() => {
    const before = document.title;
    document.title = `${title} · CLR`;
    return () => {
      document.title = before;
    };
  }, [title]);

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <a href="/" className={styles.brand}>
          <Logo size={28} />
          <span>Cognitive Load Router</span>
        </a>
      </header>
      <main className={styles.main}>
        <article className={styles.article} aria-labelledby="legal-title">
          <h1 id="legal-title">{title}</h1>
          <LegalDocument doc={doc} />
        </article>
      </main>
      <footer className={styles.footer}>
        <nav aria-label="Legal">
          <a href={DOC_PATHS[other]}>{DOC_TITLES[other]}</a>
          <a href="/delete-account">Delete your account</a>
          <a href="/" className={styles.back}>
            <ArrowLeft size={16} aria-hidden="true" />
            Back to CLR
          </a>
        </nav>
      </footer>
    </div>
  );
}
