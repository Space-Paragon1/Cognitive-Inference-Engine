/* Help and feedback: how CLR works in three lines, then a form that sends a
   problem, an idea or anything else to the engine (kept with the account).
   More shows it in a sheet on phones; Settings has it as a section on desktop. */
import { useState } from "react";
import type { FormEvent } from "react";
import { CircleCheck, FlaskConical, Send } from "lucide-react";
import { FEEDBACK_MAX, HttpError, sendFeedback } from "../../api/client";
import type { FeedbackKind } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { isSampleMode, startSampleMode, stopSampleMode } from "../../sample/sampleMode";
import { Button } from "../Button";
import { PrivacyPromise } from "../PrivacyPromise";
import { SegmentedControl } from "../SegmentedControl";
import { TextField } from "../TextField";
import styles from "./HelpAndFeedback.module.css";

const PLACEHOLDER: Record<FeedbackKind, string> = {
  problem: "What happened, and what did you expect?",
  idea: "What would make CLR better for you?",
  other: "Anything you'd like to tell us.",
};

export function HowClrWorks() {
  return (
    <div className={styles.help}>
      <p>CLR estimates how mentally loaded you are, every 2 seconds, from how you work. Then it adjusts your timers, your task order and your notifications.</p>
      <PrivacyPromise flat />
      <p>You can export or delete your data any time in Settings, under Privacy.</p>
    </div>
  );
}

export function FeedbackForm() {
  const { user } = useAuth();
  const [kind, setKind] = useState<FeedbackKind>("problem");
  const [message, setMessage] = useState("");
  const [mayContact, setMayContact] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [sent, setSent] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!message.trim()) {
      setError("Write something first.");
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      await sendFeedback(kind, message.trim(), mayContact);
      setSent(true);
      setMessage("");
    } catch (err) {
      const status = err instanceof HttpError ? err.status : 0;
      setError(
        status === 429
          ? "You can send 5 an hour. Try again later; your message is still here."
          : status === 0
            ? "Couldn't send. Check your connection and try again."
            : "Couldn't send. Try again in a moment."
      );
    } finally {
      setBusy(false);
    }
  };

  if (sent) {
    return (
      <div className={styles.sent} role="status">
        <CircleCheck size={24} aria-hidden="true" />
        <b>Thanks, it's sent.</b>
        <span>{mayContact ? `If there's a question about it, CLR will email ${user?.email ?? "you"}.` : "It's read by the people who make CLR."}</span>
        <Button variant="ghost" size="sm" onClick={() => setSent(false)}>
          Send something else
        </Button>
      </div>
    );
  }

  const left = FEEDBACK_MAX - message.length;
  return (
    <form className={styles.form} onSubmit={submit} noValidate>
      <SegmentedControl
        block
        size="sm"
        label="What kind of feedback"
        value={kind}
        onChange={setKind}
        options={[
          { value: "problem", label: "Problem" },
          { value: "idea", label: "Idea" },
          { value: "other", label: "Other" },
        ]}
      />
      <TextField
        textarea
        label="Your feedback"
        value={message}
        onChange={(v) => {
          setMessage(v.slice(0, FEEDBACK_MAX));
          if (error) setError(undefined);
        }}
        placeholder={PLACEHOLDER[kind]}
        error={error}
        help="Please don't include passwords or anything private."
        aside={left <= 200 ? <span className={styles.count}>{left} left</span> : undefined}
      />
      <label className={styles.check}>
        <input type="checkbox" checked={mayContact} onChange={(e) => setMayContact(e.target.checked)} />
        <span className={styles.box} aria-hidden="true" />
        <span>CLR can email me about this{user?.email ? ` at ${user.email}` : ""}.</span>
      </label>
      <Button type="submit" icon={Send} loading={busy} loadingLabel="Sending…">
        Send feedback
      </Button>
    </form>
  );
}

export function HelpAndFeedback() {
  return (
    <div className={styles.stack}>
      <HowClrWorks />
      <SampleData />
      <section className={styles.feedback} aria-labelledby="feedback-title">
        <h3 id="feedback-title" className={styles.title}>
          Send feedback
        </h3>
        <FeedbackForm />
      </section>
    </div>
  );
}

/** Sample data on demand (a demo, or a look at what CLR does), and the way back. */
function SampleData() {
  const on = isSampleMode();
  return (
    <section className={styles.feedback} aria-labelledby="sample-title">
      <h3 id="sample-title" className={styles.title}>
        Sample data
      </h3>
      <p className={styles.sampleText}>
        {on
          ? "Showing a made-up study session. Nothing is saved to your account, and your tasks and timers are your own."
          : "See what CLR does with a made-up study session. Nothing is saved to your account, and your own data is kept as it is."}
      </p>
      <Button variant="secondary" icon={FlaskConical} className={styles.sampleButton} onClick={() => (on ? stopSampleMode() : startSampleMode("manual"))}>
        {on ? "Show my data" : "Show sample data"}
      </Button>
    </section>
  );
}
