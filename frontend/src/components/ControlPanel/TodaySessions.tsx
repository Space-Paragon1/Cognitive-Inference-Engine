import { useCallback, useEffect, useState } from "react";
import { getTimerSessions } from "../../api/client";
import { useTimer } from "../../live/TimerState";
import { startOfToday } from "../../live/useToday";
import { asContext } from "../../lib/domain";
import { clock, minutes } from "../../lib/format";
import { sessionType } from "../../lib/sessions";
import type { TimerSession } from "../../types";
import { Card } from "../Card";
import { ContextPill } from "../ContextPill";
import { SkeletonLines, SkeletonRegion } from "../Skeleton";
import styles from "./TodaySessions.module.css";
import { LoadError } from "../LoadError";

/** Today's sessions table under the timers: each focus-mode session and
 * Pomodoro run the engine recorded today, newest first. */
export function TodaySessions() {
  const [rows, setRows] = useState<TimerSession[] | null>(null);
  const [error, setError] = useState(false);
  const t = useTimer();
  const load = useCallback(
    () =>
      getTimerSessions(Math.floor(startOfToday() / 1000))
        .then((s) => {
          setRows(s);
          setError(false);
        })
        .catch(() => setError(true)),
    []
  );
  // Reload when a session starts or stops, here or on another device.
  const running = `${t.focus?.active ? t.focus.session_id ?? "on" : ""}|${t.pomodoro && t.pomodoro.phase !== "idle" ? "on" : ""}`;
  useEffect(() => {
    load();
  }, [load, running]);
  useEffect(() => {
    const id = window.setInterval(load, 60000);
    return () => window.clearInterval(id);
  }, [load]);

  const total = (rows ?? []).reduce((a, s) => a + s.minutes, 0);
  return (
    <Card title="Today’s sessions" titleId="sessions-title" meta={rows?.length ? <span className={styles.num}>{rows.length} · {minutes(total)}</span> : undefined}>
      {error && !rows ? (
        <LoadError compact title="Couldn't load today's sessions" body="Your data is safe. Try again in a moment." offlineWhat="Today's sessions load" onRetry={load} />
      ) : (
        <SkeletonRegion loading={rows == null} label="Loading sessions" fallback={<SkeletonLines count={3} height={18} />}>
          {rows && rows.length === 0 ? (
            <p className={styles.none}>No sessions yet today. Start a Pomodoro or focus mode and it shows up here.</p>
          ) : (
            <div className={styles.scroll}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th scope="col">Session</th>
                    <th scope="col" className={styles.right}>
                      Length
                    </th>
                    <th scope="col" className={styles.right}>
                      Avg load
                    </th>
                    <th scope="col">Mostly</th>
                  </tr>
                </thead>
                <tbody>
                  {(rows ?? []).map((s) => (
                    <tr key={s.id}>
                      <td>
                        <span className={styles.strong}>{clock(s.started_at * 1000)}</span>
                        <span className={styles.type}>{sessionType(s)}</span>
                      </td>
                      <td className={styles.right}>
                        {s.ended_at == null ? <span className={styles.running}>Running</span> : minutes(s.minutes)}
                      </td>
                      <td className={styles.right}>
                        {s.avg_load == null ? <span aria-label="No readings">—</span> : `${Math.round(s.avg_load * 100)}%`}
                      </td>
                      <td>{s.dominant_context ? <ContextPill context={asContext(s.dominant_context)} size="sm" /> : <span aria-label="No readings">—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </SkeletonRegion>
      )}
    </Card>
  );
}
