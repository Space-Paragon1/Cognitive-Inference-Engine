import { Eye, PersonStanding, Wind } from "lucide-react";
import { useGaugeState } from "../../live/LiveState";
import { useSettings } from "../../live/SettingsState";
import { useTimer } from "../../live/TimerState";
import { pomodoroMinutes } from "../../lib/order";
import { Button } from "../Button";
import { useToast } from "../Toast";
import { BreathingDisc, Timer, isBreak } from "./Timer";
import styles from "./BreakScreen.module.css";

const TIPS = [
  { icon: Wind, text: "Breathe with the circle: in as it grows, out as it shrinks." },
  { icon: Eye, text: "Look at something 6 metres away for 20 seconds." },
  { icon: PersonStanding, text: "Stand up and roll your shoulders." },
];

/** A break takes over the whole canvas in the rest palette: no sidebar, no numbers but the countdown. */
export function BreakScreen({ mobile = false }: { mobile?: boolean }) {
  const t = useTimer();
  const g = useGaugeState();
  const { thresholds, settings } = useSettings();
  const toast = useToast();
  const p = t.pomodoro;
  if (!p || !isBreak(p.phase)) return null;
  const phase = p.phase;
  const long = phase === "long_break";
  // A break taken outside a Pomodoro ("Take 5 minutes"): no session count, idle after.
  const standalone = p.standalone ?? false;
  const done = p.sessions_completed % 4 || (p.sessions_completed > 0 ? 4 : 0);
  const next = g.load == null ? 25 : pomodoroMinutes(g.load, thresholds.high, thresholds.fatigue);
  const eased = g.load != null && t.loadAtStart != null && g.load < t.loadAtStart;
  const easedText = eased && g.load != null ? ` Your load has eased to ${Math.round(g.load * 100)}%.` : "";
  const nextLine = standalone ? `Come back when the timer ends, or sooner if you feel ready.${easedText}` : `Next: ${next} min focus.${easedText}`;
  const remaining = t.pomodoroRemaining;
  const total = p.duration_seconds;
  const endBreak = () => {
    t.skip().catch(() =>
      toast.show({ key: "skip", title: standalone ? "Couldn't end the break" : "Couldn't start the next session", body: "Check your connection and try again.", tone: "critical" })
    );
  };
  // Switch between the student's short and long break. The break keeps its start,
  // so a short break isn't offered once that much time has gone by.
  const shortMin = Math.round((settings?.short_break_seconds ?? 300) / 60);
  const longMin = Math.round((settings?.long_break_seconds ?? 1200) / 60);
  const elapsed = Math.max(0, total - remaining);
  const switchTo = long ? (elapsed < shortMin * 60 - 30 ? { long: false, minutes: shortMin } : null) : longMin * 60 > total ? { long: true, minutes: longMin } : null;
  const changeLength = (to: { long: boolean }) =>
    t.takeBreak({ long: to.long }).catch(() => toast.show({ key: "break", title: "Couldn't change the break", body: "Check your connection and try again.", tone: "critical" }));
  const ring = mobile ? 300 : 420;

  return (
    <section className={[styles.rest, mobile && styles.mobile].filter(Boolean).join(" ")} aria-labelledby="break-title">
      <p className={styles.overline}>
        {long ? "Long break" : "Short break"}
        {standalone ? "" : ` · ${done} of 4 done`}
      </p>
      <div className={styles.ringWrap} style={{ width: ring, height: ring }}>
        <div className={styles.disc}>
          <BreathingDisc size={ring} />
        </div>
        <div className={styles.timer}>
          <Timer phase={phase} remainingSeconds={remaining} totalSeconds={total} sessionsCompleted={p.sessions_completed} hideSessions size={mobile ? 230 : 300} />
        </div>
      </div>
      <div className={styles.text}>
        <h1 id="break-title" className={styles.title} tabIndex={-1}>
          Step away for a few minutes.
        </h1>
        {mobile ? (
          <p className={styles.muted}>Breathe with the circle. Look at something far away.{eased && g.load != null ? ` Your load has eased to ${Math.round(g.load * 100)}%.` : ""}</p>
        ) : (
          <>
            <ul className={styles.tips}>
              {TIPS.map((tip) => {
                const Icon = tip.icon;
                return (
                  <li key={tip.text}>
                    <Icon size={20} aria-hidden="true" />
                    <span>{tip.text}</span>
                  </li>
                );
              })}
            </ul>
            <p className={styles.next}>{nextLine}</p>
          </>
        )}
        <div className={styles.actions}>
          <Button variant="rest" size={mobile ? "lg" : "md"} block={mobile} onClick={endBreak}>
            I&rsquo;m back early
          </Button>
          <Button variant="rest-ghost" block={mobile} onClick={endBreak}>
            Skip break
          </Button>
        </div>
        {switchTo && (
          <button type="button" className={styles.switch} onClick={() => changeLength(switchTo)}>
            {switchTo.long ? `Need longer? Make it ${switchTo.minutes} minutes` : `Make it ${switchTo.minutes} minutes instead`}
          </button>
        )}
      </div>
    </section>
  );
}
