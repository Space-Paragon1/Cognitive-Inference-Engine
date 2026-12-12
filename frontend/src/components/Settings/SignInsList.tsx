/* Settings → Account: where the student is signed in, with a way to sign out of
   any other phone or browser, or all of them at once. Paired sources (the
   extensions) aren't here: they are under Connected sources. */
import { useCallback, useEffect, useState } from "react";
import { Laptop, LogOut, Smartphone } from "lucide-react";
import { endOtherSignIns, endSignIn, listSignIns } from "../../api/client";
import type { SignIn } from "../../api/client";
import { ago, fullDate } from "../../lib/format";
import { Banner } from "../Banner";
import { Button } from "../Button";
import { useToast } from "../Toast";
import styles from "./SignInsList.module.css";

/** Sign-ins renew about every 15 minutes, so "last used" is only that precise. */
const RECENT_MS = 20 * 60_000;

export function lastActive(s: SignIn, now = Date.now()): string {
  if (s.current) return "Active now";
  const ms = s.last_used_at * 1000;
  return now - ms < RECENT_MS ? "Active recently" : `Last active ${ago(ms, now)} ago`;
}

function isPhone(label: string) {
  return /Android|iPhone|iPad/.test(label);
}

/** `bare` leaves out the heading and the line above it, for a sheet that has its own title. */
export function SignInsList({ bare = false }: { bare?: boolean }) {
  const toast = useToast();
  const [signIns, setSignIns] = useState<SignIn[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<number | "others" | null>(null);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      setSignIns(await listSignIns());
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const endOne = async (s: SignIn) => {
    setBusy(s.id);
    try {
      await endSignIn(s.id);
      toast.show({ title: `Signed out of ${s.label}.` });
    } catch {
      toast.show({ title: "Couldn't sign out there.", body: "Check your connection and try again.", tone: "critical" });
    } finally {
      setBusy(null);
      void load();
    }
  };

  const endOthers = async () => {
    setBusy("others");
    try {
      const n = await endOtherSignIns();
      toast.show({ title: n === 1 ? "Signed out of 1 other device." : `Signed out of ${n} other devices.` });
    } catch {
      toast.show({ title: "Couldn't sign out of your other devices.", body: "Check your connection and try again.", tone: "critical" });
    } finally {
      setBusy(null);
      void load();
    }
  };

  const others = signIns?.filter((s) => !s.current).length ?? 0;

  return (
    <div className={bare ? styles.bare : styles.block}>
      {!bare && <h3 className={styles.title}>Where you're signed in</h3>}
      {failed && !signIns && <Banner tone="critical" title="Couldn't load where you're signed in." body="Check your connection." action={{ label: "Retry", onClick: () => void load() }} />}
      {!signIns && !failed && <p className={styles.note}>Loading…</p>}
      {signIns && (
        <ul className={styles.list}>
          {signIns.map((s) => {
            const Icon = isPhone(s.label) ? Smartphone : Laptop;
            return (
              <li key={s.id} className={styles.row}>
                <Icon size={18} aria-hidden="true" className={styles.icon} />
                <span className={styles.text}>
                  <b>
                    {s.label}
                    {s.current && <span className={styles.here}>This device</span>}
                  </b>
                  <small>
                    Signed in {fullDate(s.created_at * 1000)} · {lastActive(s)}
                  </small>
                </span>
                {!s.current && (
                  <Button variant="ghost" size="sm" loading={busy === s.id} loadingLabel="Signing out…" disabled={busy !== null && busy !== s.id} onClick={() => void endOne(s)} aria-label={`Sign out of ${s.label}`}>
                    Sign out
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {signIns && (
        <div className={styles.footer}>
          <p className={styles.note}>{others === 0 ? "You're only signed in here." : "Lost a phone, or used a shared computer? Sign out there from here."}</p>
          {others > 0 && (
            <Button variant="secondary" size="sm" icon={LogOut} loading={busy === "others"} loadingLabel="Signing out…" disabled={busy !== null && busy !== "others"} onClick={() => void endOthers()}>
              Sign out of all other devices
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
