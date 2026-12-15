/* The weekly reflection: a few observations about the week, with "Not helpful".
   The engine works them out by rules from the student's own readings
   (GET /insights/reflection). When that can't be read (offline, an older engine,
   sample data) the app's own shorter version from the week's numbers is shown. */
import { useEffect, useState } from "react";
import { PenLine } from "lucide-react";
import { getReflection, sendReflectionFeedback } from "../../api/client";
import { localZone, reflectionObservations, type Reflection } from "../../lib/insights";
import { navigate } from "../../lib/router";
import type { ReflectionObservation, WeekReflection } from "../../types";
import { Button } from "../Button";
import { Card } from "../Card";
import { useToast } from "../Toast";
import styles from "./WeeklyReflection.module.css";

const HIDDEN_KEY = "clr_reflection_hidden";

function readHidden(week: string) {
  try {
    return localStorage.getItem(HIDDEN_KEY) === week;
  } catch {
    return false;
  }
}

function writeHidden(week: string | null) {
  try {
    if (week) localStorage.setItem(HIDDEN_KEY, week);
    else localStorage.removeItem(HIDDEN_KEY);
  } catch {
    /* storage blocked: hidden for this visit */
  }
}

/** The text with its ``strong`` words in bold. */
export function Observation({ o }: { o: ReflectionObservation }) {
  const at = o.strong ? o.text.indexOf(o.strong) : -1;
  if (at < 0) return <>{o.text}</>;
  return (
    <>
      {o.text.slice(0, at)}
      <b>{o.strong}</b>
      {o.text.slice(at + o.strong.length)}
    </>
  );
}

/** The engine's reflection for the week; null until it's read, or if it can't be. */
function useEngineReflection(week: string, refresh: unknown) {
  const [r, setR] = useState<WeekReflection | null>(null);
  useEffect(() => {
    let live = true;
    getReflection(week, localZone())
      .then((x) => live && setR(x))
      .catch(() => live && setR(null));
    return () => {
      live = false;
    };
  }, [week, refresh]);
  return r;
}

export function WeeklyReflection({ reflection, week }: { reflection: Reflection | null; week: string }) {
  const toast = useToast();
  // Re-read when the week's numbers change (this week refreshes every few minutes).
  const engine = useEngineReflection(week, reflection);
  const [hidden, setHidden] = useState(() => readHidden(week));
  useEffect(() => setHidden(readHidden(week)), [week]);
  // "Not helpful" given on another device hides it here too.
  useEffect(() => {
    if (engine?.week_start === week && engine.helpful === false) setHidden(true);
  }, [engine, week]);

  // An answer for the week before (just switched) is no answer for this one.
  const mine = engine?.week_start === week ? engine : null;
  const observations = mine ? (mine.ready ? mine.observations : []) : reflectionObservations(reflection);
  const [lead, ...more] = observations;

  const show = () => {
    writeHidden(null);
    setHidden(false);
    sendReflectionFeedback(week, null, []).catch(() => {});
  };
  const notHelpful = () => {
    writeHidden(week);
    setHidden(true);
    sendReflectionFeedback(
      week,
      false,
      observations.map((o) => o.id)
    ).catch(() => {});
    toast.show({
      title: "Thanks for telling us.",
      body: "This week's reflection is hidden. It helps us change what isn't useful.",
      actions: [{ label: "Undo", onClick: show }],
    });
  };

  const title = (
    <>
      <PenLine size={18} aria-hidden="true" className={styles.icon} />
      Weekly reflection
    </>
  );

  if (hidden) {
    return (
      <Card title={title} titleId="reflection-title" className={styles.card}>
        <p className={styles.sub}>Hidden for this week.</p>
        <div className={styles.actions}>
          <Button variant="ghost" size="sm" onClick={show}>
            Show it again
          </Button>
        </div>
      </Card>
    );
  }

  return (
    <Card title={title} titleId="reflection-title" className={styles.card}>
      {lead ? (
        <>
          <p className={styles.lead}>
            <Observation o={lead} />
          </p>
          {more.length > 0 && (
            <ul className={styles.list}>
              {more.map((o) => (
                <li key={o.id} className={styles.more}>
                  <Observation o={o} />
                </li>
              ))}
            </ul>
          )}
          <p className={styles.sub}>Worked out from your own numbers. Never shared.</p>
          <div className={styles.actions}>
            <Button variant="secondary" size="sm" onClick={() => navigate("tasks")}>
              Plan next week
            </Button>
            <Button variant="ghost" size="sm" onClick={notHelpful}>
              Not helpful
            </Button>
          </div>
        </>
      ) : (
        <p className={styles.more}>Your reflection appears after about half an hour of focus this week.</p>
      )}
    </Card>
  );
}
