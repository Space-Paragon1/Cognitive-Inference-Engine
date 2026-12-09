/* A legal document in a sheet, so the app can show it without leaving the
   screen (the sign-up form keeps what was typed) and on phones, whose app pages
   aren't on the web. */
import { useEffect, useState } from "react";
import { BottomSheet } from "../BottomSheet";
import { Button } from "../Button";
import { DOC_TITLES } from "./facts";
import type { LegalDocKind } from "./facts";
import { LegalDocument } from "./LegalDocument";
import styles from "./Legal.module.css";

export function LegalSheet({ doc, onClose }: { doc: LegalDocKind | null; onClose: () => void }) {
  // Keep showing the last document while the sheet slides away.
  const [shown, setShown] = useState<LegalDocKind>(doc ?? "privacy");
  useEffect(() => {
    if (doc) setShown(doc);
  }, [doc]);
  const current = doc ?? shown;

  return (
    <BottomSheet
      open={doc !== null}
      title={DOC_TITLES[current]}
      onClose={onClose}
      actions={
        <Button variant="secondary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <div className={styles.inSheet}>
        <LegalDocument doc={current} />
      </div>
    </BottomSheet>
  );
}
