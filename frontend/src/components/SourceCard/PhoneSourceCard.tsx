import { useCallback, useEffect, useState } from "react";
import { App as CapApp } from "@capacitor/app";
import { Smartphone } from "lucide-react";
import { postTelemetry } from "../../api/client";
import { ago } from "../../lib/format";
import { onPhoneSource, phoneSource, PhoneUsage, savePhoneSource, syncPhone } from "../../lib/phoneUsage";
import { Button } from "../Button";
import styles from "./SourceCard.module.css";

/** "This phone" (Android only): off until the student turns it on and allows usage access. */
export function PhoneSourceCard() {
  const [source, setSource] = useState(phoneSource);
  const [granted, setGranted] = useState<boolean | null>(null);

  const check = useCallback(() => {
    PhoneUsage.status()
      .then((s) => {
        setGranted(s.granted);
        if (s.granted) void syncPhone(postTelemetry);
      })
      .catch(() => setGranted(false));
  }, []);

  useEffect(() => {
    check();
    const off = onPhoneSource(() => setSource(phoneSource()));
    // Back from Android's settings: see whether access was allowed.
    const handle = CapApp.addListener("appStateChange", ({ isActive }) => isActive && check());
    return () => {
      off();
      void handle.then((h) => h.remove());
    };
  }, [check]);

  const turnOn = () => {
    savePhoneSource({ on: true, since: Date.now() });
    if (granted) check();
    else void PhoneUsage.openSettings();
  };
  const turnOff = () => savePhoneSource({ on: false, since: 0 });

  const on = source.on && granted;
  return (
    <div className={[styles.source, on && styles.connected].filter(Boolean).join(" ")}>
      <span className={styles.icon} aria-hidden="true">
        <Smartphone size={22} />
      </span>
      <div>
        <p className={styles.name}>
          This phone<span className={styles.optional}>Optional</span>
        </p>
        <p className={styles.desc}>Which app is in front and when the screen turns on or off. Never what&rsquo;s in an app.</p>
      </div>
      <div className={styles.state}>
        {on && (
          <div className={styles.between}>
            <span className={styles.status} role="status">
              <b aria-hidden="true" />
              On{source.sentAt ? ` · last sent ${ago(source.sentAt)} ago` : " · sends when CLR is open"}
            </span>
            <Button variant="ghost" size="sm" onClick={turnOff}>
              Turn off
            </Button>
          </div>
        )}
        {source.on && granted === false && (
          <>
            <p className={styles.desc} role="status">
              Allow usage access for CLR in Android&rsquo;s settings, then come back.
            </p>
            <div className={styles.between}>
              <Button variant="secondary" size="sm" onClick={() => void PhoneUsage.openSettings()}>
                Open settings
              </Button>
              <Button variant="ghost" size="sm" onClick={turnOff}>
                Cancel
              </Button>
            </div>
          </>
        )}
        {!source.on && (
          <div>
            <Button variant="secondary" size="sm" onClick={turnOn}>
              Turn on
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
