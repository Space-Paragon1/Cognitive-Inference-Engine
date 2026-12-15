import { WifiOff } from "lucide-react";
import type { ConnectionStatusProps, SourceKind } from "../../types/ui";
import { SOURCE_ORDER, SOURCES } from "../../lib/domain";
import styles from "./ConnectionStatus.module.css";

type Props = ConnectionStatusProps & {
  /** Which source chips to show. Default: all four. */
  kinds?: SourceKind[];
  /** Sources paired to this account. When known, sources that were never set
      up are left out, so a grey chip always means "set up, but quiet". */
  paired?: Partial<Record<SourceKind, boolean>>;
};

const QUIET = "Connected, but nothing in the last 2 minutes";

const LABEL = { live: "Live", reconnecting: "Reconnecting…", offline: "Offline" } as const;

function seenText(s: number) {
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.round(m / 60)} h`;
}

/** Live / Reconnecting… / Offline plus which sources are sending right now. */
export function ConnectionStatus({ status, sources, lastSeenSeconds, kinds = SOURCE_ORDER, paired }: Props) {
  const shown = paired && sources ? kinds.filter((k) => paired[k] || sources[k]) : kinds;
  const badge = (
    <span
      className={[styles.conn, status === "offline" && styles.offline].filter(Boolean).join(" ")}
      data-tone={status === "live" ? "positive" : status === "reconnecting" ? "caution" : undefined}
    >
      {status === "live" && <span className={styles.dot} aria-hidden="true" />}
      {status === "reconnecting" && <span className={styles.ring} aria-hidden="true" />}
      {status === "offline" && <WifiOff size={14} aria-hidden="true" />}
      {LABEL[status]}
    </span>
  );

  return (
    <div className={styles.wrap} role="status">
      {badge}
      {status !== "live" && lastSeenSeconds != null && (
        <span className={styles.seen}>Last reading {seenText(lastSeenSeconds)} ago</span>
      )}
      {sources && shown.length > 0 && (
        <ul className={styles.sources} aria-label="Sources">
          {shown.map((k) => {
            const on = !!sources[k];
            return (
              <li
                key={k}
                className={[styles.source, !on && styles.quiet].filter(Boolean).join(" ")}
                title={on ? "Sending now" : QUIET}
              >
                <b aria-hidden="true" />
                {SOURCES[k].label}
                <span className="sr-only">{on ? ", sending" : ", quiet"}</span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
