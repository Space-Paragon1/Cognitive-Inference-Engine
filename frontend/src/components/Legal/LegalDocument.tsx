/* One legal document with its status line: the date it took effect, or a draft
   notice while the text waits for review or a fact is missing (facts.ts). */
import { FileText } from "lucide-react";
import { fullDate } from "../../lib/format";
import { Banner } from "../Banner";
import { FACTS, isDraft } from "./facts";
import type { LegalDocKind } from "./facts";
import { PrivacyPolicy } from "./PrivacyPolicy";
import { Terms } from "./Terms";
import styles from "./Legal.module.css";

function effectiveDate(): string | null {
  if (!FACTS.effective) return null;
  const [y, m, d] = FACTS.effective.split("-").map(Number);
  return fullDate(new Date(y, m - 1, d).getTime());
}

export function LegalStatus() {
  if (isDraft()) {
    return (
      <Banner
        tone="caution"
        icon={FileText}
        title="Draft, not in effect yet."
        body="This text is waiting for review. Highlighted parts still need filling in."
      />
    );
  }
  return <p className={styles.status}>In effect from {effectiveDate()}</p>;
}

export function LegalDocument({ doc }: { doc: LegalDocKind }) {
  return (
    <>
      <LegalStatus />
      {doc === "privacy" ? <PrivacyPolicy /> : <Terms />}
    </>
  );
}
