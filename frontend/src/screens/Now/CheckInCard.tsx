import { useEffect, useRef } from "react";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { CHECK_IN_LINK_ID, FELT_OPTIONS } from "../../lib/checkIn";
import type { CheckInApi } from "../../live/useCheckIn";
import type { InviteApi } from "../../live/useCheckInInvite";
import styles from "./CheckInCard.module.css";

/** "How loaded do you feel?": five answers, kept as a label next to CLR's estimate.
 *  CLR's own reading is shown only after answering, so it can't sway the answer. */
export function CheckInCard({ checkIn }: { checkIn: CheckInApi }) {
  const { prompted, sending, error, answer, dismiss } = checkIn;
  const first = useRef<HTMLButtonElement>(null);
  // Opened from "Does this feel right?": bring it into view and put focus on the first answer.
  useEffect(() => {
    if (prompted || !first.current) return;
    first.current.scrollIntoView({ block: "nearest" });
    first.current.focus({ preventScroll: true });
  }, [prompted]);
  return (
    <Card title="How loaded do you feel?" titleId="checkin-title" className={styles.card}>
      <p className={styles.sub}>Your answer helps CLR learn how you work. It's kept with what CLR estimated just now.</p>
      <div className={styles.options} role="group" aria-labelledby="checkin-title">
        {FELT_OPTIONS.map((o) => (
          <button key={o.value} ref={o.value === 1 ? first : undefined} type="button" className={styles.option} data-felt={o.value} disabled={sending} onClick={() => answer(o.value)}>
            <span className={styles.dot} aria-hidden="true" />
            {o.label}
          </button>
        ))}
      </div>
      {error && (
        <p className={styles.error} role="alert">
          {error}
        </p>
      )}
      <div className={styles.foot}>
        <Button variant="ghost" size="sm" onClick={dismiss} disabled={sending}>
          {prompted ? "Not now" : "Cancel"}
        </Button>
      </div>
    </Card>
  );
}

/** "Help CLR learn": invites a student who left check-ins off to turn them on. */
export function CheckInInvite({ invite }: { invite: InviteApi }) {
  return (
    <Card title="Help CLR learn how you work" titleId="checkin-invite-title" className={styles.card}>
      <p className={styles.sub}>
        CLR can ask “How loaded do you feel?” about once an hour, never during focus. Five taps, and each answer teaches its estimate what high load feels like
        to you.
      </p>
      <div className={styles.inviteActions}>
        <Button size="sm" onClick={invite.accept}>
          Ask me every hour
        </Button>
        <Button variant="ghost" size="sm" onClick={invite.dismiss}>
          Not now
        </Button>
      </div>
    </Card>
  );
}

/** "Does this feel right?" under the reading: check in any time. */
export function CheckInLink({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" id={CHECK_IN_LINK_ID} className={styles.link} onClick={onClick}>
      Does this feel right?
    </button>
  );
}
