/* Pieces both legal documents are written with. */
import type { ReactNode } from "react";
import { FACTS } from "./facts";
import styles from "./Legal.module.css";

/** A fact from facts.ts, or its gap highlighted while it's missing. */
export function Fill({ value, label }: { value: string | number | null; label: string }) {
  if (value === null) return <mark className={styles.fill}>{label}</mark>;
  return <>{value}</>;
}

export function Operator() {
  return <Fill value={FACTS.operator} label="who runs CLR" />;
}

export function Contact() {
  const email = FACTS.contact;
  if (!email) return <Fill value={null} label="contact email" />;
  return <a href={`mailto:${email}`}>{email}</a>;
}

export function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className={styles.section} aria-labelledby={`legal-${id}`}>
      <h2 id={`legal-${id}`}>{title}</h2>
      {children}
    </section>
  );
}

/** "Sends" and "Keeps" for one source of activity. */
export function SourceData({ name, sends, keeps }: { name: string; sends: ReactNode; keeps: ReactNode }) {
  return (
    <div className={styles.source}>
      <h3>{name}</h3>
      <dl>
        <dt>Sends</dt>
        <dd>{sends}</dd>
        <dt>CLR keeps</dt>
        <dd>{keeps}</dd>
      </dl>
    </div>
  );
}
