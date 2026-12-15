import { useCallback, useEffect, useState } from "react";
import { HttpError, listCheckIns, postCheckIn, undoCheckIn } from "../api/client";
import { useToast } from "../components/Toast";
import { CHECK_IN_LINK_ID, SNOOZE_KEY, checkInDue, thanksLine } from "../lib/checkIn";
import type { Felt } from "../lib/checkIn";
import { useGaugeState } from "./LiveState";
import { useSettings } from "./SettingsState";
import { useTimer } from "./TimerState";
import { isSampleMode } from "../sample/sampleMode";

/** The question is about to close: don't leave keyboard focus on a button that's gone. */
function refocus() {
  const inCard = document.activeElement?.closest("[aria-labelledby='checkin-title']");
  if (inCard) window.requestAnimationFrame(() => document.getElementById(CHECK_IN_LINK_ID)?.focus());
}

function readSnooze(): number | null {
  const v = Number(localStorage.getItem(SNOOZE_KEY));
  return Number.isFinite(v) && v > 0 ? v : null;
}

export interface CheckInApi {
  /** Show the question: the app is asking, or the student opened it. */
  open: boolean;
  /** The app asked (Settings), rather than the student choosing to. */
  prompted: boolean;
  sending: boolean;
  error: string | null;
  /** "Does this feel right?": open it now, whatever the setting. */
  ask: () => void;
  answer: (felt: Felt) => Promise<void>;
  /** "Not now": close, and don't ask again for one interval. */
  dismiss: () => void;
}

/** "How loaded do you feel?" on the Now screen. */
export function useCheckIn(): CheckInApi {
  const { settings } = useSettings();
  const g = useGaugeState();
  const timer = useTimer();
  const toast = useToast();
  const [lastAt, setLastAt] = useState<number | null>(null);
  const [known, setKnown] = useState(false);
  const [snoozedAt, setSnoozedAt] = useState<number | null>(readSnooze);
  const [manual, setManual] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const every = settings?.check_in_every_minutes ?? 0;
  const live = g.load != null && g.status === "live";
  const focusing = !!timer.focus?.active || timer.pomodoro?.phase === "work";

  // When the student last checked in, from any device. Only needed when the app may ask.
  useEffect(() => {
    if (!every || known) return;
    let gone = false;
    listCheckIns(1)
      .then((r) => {
        if (gone) return;
        setLastAt(r.check_ins[0] ? r.check_ins[0].created_at * 1000 : null);
        setKnown(true);
      })
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [every, known]);

  // Look again each minute.
  useEffect(() => {
    if (!every) return;
    const id = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(id);
  }, [every]);

  // Never while sample data is showing: the answers label the load model's training data.
  const due = known && !isSampleMode() && checkInDue({ every, lastAt, snoozedAt, now, live, focusing });
  const open = manual || due;

  const ask = useCallback(() => {
    if (isSampleMode()) return;
    setError(null);
    setManual(true);
  }, []);

  const dismiss = useCallback(() => {
    refocus();
    setManual(false);
    setError(null);
    if (!manual) {
      const t = Date.now();
      localStorage.setItem(SNOOZE_KEY, String(t));
      setSnoozedAt(t);
    }
  }, [manual]);

  const answer = useCallback(
    async (felt: Felt) => {
      setSending(true);
      setError(null);
      const before = lastAt;
      try {
        const saved = await postCheckIn(felt, !manual);
        setLastAt(saved.created_at * 1000);
        setKnown(true);
        refocus();
        setManual(false);
        toast.show({
          key: "check-in",
          title: "Thanks",
          body: thanksLine(saved.load_score),
          tone: "positive",
          actions: [
            {
              label: "Undo",
              onClick: () => {
                undoCheckIn(saved.id)
                  .then(() => setLastAt(before))
                  .catch(() => toast.show({ key: "check-in-undo", title: "Couldn't undo that", body: "Try again in a moment." }));
              },
            },
          ],
        });
      } catch (e) {
        setError(e instanceof HttpError && e.status === 429 ? "That's a lot of check-ins for one hour. Try again later." : "Couldn't save that. Check your connection and try again.");
      } finally {
        setSending(false);
      }
    },
    [lastAt, manual, toast]
  );

  return { open, prompted: !manual, sending, error, ask, answer, dismiss };
}
