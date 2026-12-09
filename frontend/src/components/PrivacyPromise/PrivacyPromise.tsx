/* What CLR reads and what it never reads (voice.md, ScreenOnboarding step 2). One
   source of truth for onboarding, the privacy policy and More → Help. */
import { Check, X } from "lucide-react";
import styles from "./PrivacyPromise.module.css";

export const READS = [
  "Tab and window switches, with the site or app name (never the page)",
  "Typing rhythm and pauses",
  "Compile errors and their frequency",
  "Idle time and scrolling",
  "LMS page visits (if you connect it)",
];

export const NEVER_READS = ["What you type", "Text on any page", "What's in your files or code", "Grades, messages or passwords", "Your camera or microphone"];

export function PrivacyPromise({ flat = false, level = 2 }: { flat?: boolean; level?: 2 | 3 }) {
  const H = level === 3 ? "h3" : "h2";
  return (
    <div className={[styles.lists, flat && styles.flat].filter(Boolean).join(" ")}>
      <section className={styles.card} aria-labelledby="pp-reads">
        <H id="pp-reads" className={styles.overline}>
          Collected
        </H>
        <ul>
          {READS.map((t) => (
            <li key={t} data-tone="positive">
              <Check size={18} aria-hidden="true" />
              <span>{t}</span>
            </li>
          ))}
        </ul>
      </section>
      <section className={styles.card} aria-labelledby="pp-never">
        <H id="pp-never" className={styles.overline}>
          Never collected
        </H>
        <ul>
          {NEVER_READS.map((t) => (
            <li key={t} className={styles.never}>
              <X size={18} aria-hidden="true" />
              <span>{t}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
