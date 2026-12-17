import { useEffect, useState } from "react";
import { ArrowRight, Check, Copy, Plus } from "lucide-react";
import type { SourceCardProps, SourceKind } from "../../types/ui";
import { SOURCES } from "../../lib/domain";
import { mmss } from "../../lib/format";
import { Button } from "../Button";
import { Spinner } from "../Spinner";
import { DesktopAgentSetup } from "./DesktopAgentSetup";
import styles from "./SourceCard.module.css";

type Props = SourceCardProps & {
  /** Primary Connect button (the recommended source in onboarding). */
  primary?: boolean;
  /** Override the one-line description. */
  desc?: string;
  /** Busy while a pairing code is being created. */
  connecting?: boolean;
  /** The paired list hasn't arrived yet: say so rather than offer Connect for a
      source that may already be connected. */
  checking?: boolean;
  /** How many of this kind are paired (a student can pair several browsers). */
  count?: number;
  /** Get a code for one more of this kind while some are already connected. */
  onAddAnother?: () => void;
};

/** One more of each kind: every browser and every computer pairs with its own code. */
const ANOTHER: Record<SourceKind, { add: string; many: (n: number) => string }> = {
  browser: { add: "Add another browser", many: (n) => `${n} browsers` },
  lms: { add: "Add another browser", many: (n) => `${n} browsers` },
  vscode: { add: "Add another VS Code", many: (n) => `${n} VS Code windows` },
  desktop: { add: "Add another computer", many: (n) => `${n} computers` },
};

/** One data source: not connected, waiting with a pairing code, or connected. */
export function SourceCard({
  kind,
  state,
  code,
  codeExpiresIn,
  lastSeen,
  sending,
  recommended,
  optional,
  onConnect,
  onCancel,
  onDisconnect,
  primary,
  desc,
  connecting,
  checking,
  count = 0,
  onAddAnother,
}: Props) {
  const s = SOURCES[kind];
  const Icon = s.icon;
  const [left, setLeft] = useState(codeExpiresIn ?? 0);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setLeft(codeExpiresIn ?? 0);
    if (state !== "waiting" || !codeExpiresIn) return;
    const end = Date.now() + codeExpiresIn * 1000;
    const t = window.setInterval(() => setLeft(Math.max(0, Math.round((end - Date.now()) / 1000))), 1000);
    return () => window.clearInterval(t);
  }, [state, code, codeExpiresIn]);

  const copy = async () => {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className={[styles.source, state === "connected" && styles.connected].filter(Boolean).join(" ")}>
      <span className={styles.icon} aria-hidden="true">
        <Icon size={22} />
      </span>
      <div>
        <p className={styles.name}>
          {s.label}
          {recommended && <span className={styles.badge}>Recommended</span>}
          {optional && <span className={styles.optional}>Optional</span>}
        </p>
        <p className={styles.desc}>{desc ?? s.desc}</p>
      </div>
      <div className={styles.state}>
        {state === "connected" && (
          <div className={styles.between}>
            <span className={[styles.status, !sending && styles.quiet].filter(Boolean).join(" ")} role="status">
              <b aria-hidden="true" />
              {count > 1 ? `${ANOTHER[kind].many(count)} · ` : ""}
              {sending ? "Sending now" : lastSeen ? `Connected · last seen ${lastSeen}` : "Connected · quiet right now"}
            </span>
            <span className={styles.actions}>
              {onAddAnother && (
                <Button variant="secondary" size="sm" icon={Plus} loading={connecting} loadingLabel="Getting a code…" onClick={onAddAnother}>
                  {ANOTHER[kind].add}
                </Button>
              )}
              {onDisconnect && (
                <Button variant="ghost" size="sm" onClick={onDisconnect}>
                  {count > 1 ? "Disconnect all" : "Disconnect"}
                </Button>
              )}
            </span>
          </div>
        )}
        {state === "waiting" && (
          <>
            <div className={styles.code} aria-label={code ? `Pairing code ${code.split("").join(" ")}` : "Pairing code"}>
              <span aria-hidden="true">{code}</span>
              <Button variant="ghost" iconOnly icon={copied ? Check : Copy} aria-label={copied ? "Copied" : "Copy code"} onClick={copy} />
            </div>
            {kind === "desktop" && code && left > 0 && <DesktopAgentSetup code={code} />}
            <div className={styles.between}>
              <span className={styles.waiting} role="status">
                <span>
                  <Spinner size={14} />
                </span>
                {copied ? "Copied. " : ""}
                {left > 0 ? (
                  <>
                    Waiting for {s.label}… code expires in {mmss(left)}
                  </>
                ) : (
                  "This code has expired. Get a new one."
                )}
              </span>
              {left > 0
                ? onCancel && (
                    <Button variant="ghost" size="sm" onClick={onCancel}>
                      Cancel
                    </Button>
                  )
                : onConnect && (
                    <Button variant="secondary" size="sm" onClick={onConnect}>
                      New code
                    </Button>
                  )}
            </div>
          </>
        )}
        {state === "not_connected" && checking && (
          <span className={[styles.status, styles.quiet].join(" ")} role="status">
            <Spinner size={14} />
            Checking…
          </span>
        )}
        {state === "not_connected" && !checking && onConnect && (
          <div>
            <Button variant={primary ? "primary" : "secondary"} size="sm" iconRight={ArrowRight} loading={connecting} loadingLabel="Getting a code…" onClick={onConnect}>
              Connect
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
