/* "Delete everything?": the student types DELETE and their password to arm the
   button. "Keep my data" is the safe default and closes the sheet. When it's
   done the app signs out, and the sign-in screen says the account is deleted. */
import { useEffect, useState } from "react";
import { HttpError } from "../../api/client";
import { deleteMyData } from "../../api/privacy";
import { useAuth } from "../../auth/AuthContext";
import { Banner } from "../Banner";
import { BottomSheet } from "../BottomSheet";
import { Button } from "../Button";
import { ACCOUNT_DELETED_KEY } from "../../auth/notices";
import { waitText } from "../LoginPage/validate";
import { TextField } from "../TextField";
import styles from "./DeleteDataSheet.module.css";

export function DeleteDataSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { logout } = useAuth();
  const [typed, setTyped] = useState("");
  const [password, setPassword] = useState("");
  const [wrong, setWrong] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ title: string; body: string } | null>(null);
  const armed = typed.trim() === "DELETE" && password !== "";

  useEffect(() => {
    if (!open) {
      setTyped("");
      setPassword("");
      setWrong(false);
      setError(null);
    }
  }, [open]);

  const confirm = async () => {
    if (!armed) return;
    setBusy(true);
    setWrong(false);
    setError(null);
    try {
      await deleteMyData(password);
    } catch (e) {
      setBusy(false);
      if (e instanceof HttpError && e.status === 403) setWrong(true);
      else if (e instanceof HttpError && e.status === 429) setError({ title: "Too many attempts.", body: `Wait ${waitText(e.retryAfter)} and try again. Nothing was removed.` });
      else setError({ title: "Couldn't delete your data.", body: "Check your connection. Nothing was removed." });
      return;
    }
    try {
      sessionStorage.setItem(ACCOUNT_DELETED_KEY, "1");
    } catch {
      /* storage blocked: the sign-in screen just won't say so */
    }
    logout();
  };

  return (
    <BottomSheet
      open={open}
      title="Delete everything?"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            Keep my data
          </Button>
          <Button variant="danger" disabled={!armed} loading={busy} loadingLabel="Deleting…" onClick={confirm}>
            Delete forever
          </Button>
        </>
      }
    >
      <div className={styles.body}>
        <p className={styles.text}>This permanently removes your sessions, events, tasks and settings from CLR, and signs out your extensions. Your account email goes too. This cannot be undone.</p>
        <TextField
          label="Type DELETE to confirm"
          value={typed}
          onChange={setTyped}
          valid={typed.trim() === "DELETE"}
          help={typed.trim() === "DELETE" ? "Confirmed." : undefined}
          autoComplete="off"
        />
        <TextField
          label="Your password"
          type="password"
          value={password}
          onChange={(v) => {
            setPassword(v);
            setWrong(false);
          }}
          error={wrong ? "That password isn't right." : undefined}
          help={wrong ? undefined : "To make sure it's you."}
          autoComplete="current-password"
        />
        {error && <Banner tone="critical" title={error.title} body={error.body} />}
      </div>
    </BottomSheet>
  );
}
