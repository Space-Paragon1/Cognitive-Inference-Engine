/* SettingsPanel: one group per section. Engine settings (breaks, thresholds, session
   gap, blocked sites) save on their own through SettingsState (400 ms after the
   last change); notifications, vibration and the theme are kept on this device. */
import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { ALargeSmall, Bell, CircleHelp, MessageCircleQuestion, Copy, Download, Gauge, Globe, History as HistoryIcon, Lock, LogOut, Mail, Palette, Plus, RotateCcw, ShieldBan, Timer, Trash2, User, X } from "lucide-react";
import type { Icon } from "../../types/ui";
import type { SourceKind } from "../../types/ui";
import { HttpError, engineUrlForPlugins, getPushStatus, listCheckIns, sendEmailConfirmation, sendTestPush } from "../../api/client";
import { CHECK_IN_INTERVALS, intervalLabel } from "../../lib/checkIn";
import { baselinePct, suggestionDiffers } from "../../lib/baseline";
import { useBaseline } from "../../live/useBaseline";
import { exportMyData } from "../../api/privacy";
import { useAuth } from "../../auth/AuthContext";
import { useSettings } from "../../live/SettingsState";
import { usePrefs } from "../../live/PrefsState";
import { TEXT_SIZES } from "../../live/PrefsState";
import type { TextSize, ThemeChoice } from "../../live/PrefsState";
import { usePairing } from "../../live/usePairing";
import { fullDate, initials, pct } from "../../lib/format";
import { dateKey } from "../../lib/insights";
import { MAX_BLOCKED_SITES, normalizeSite, siteCount } from "../../lib/sites";
import { saveFile } from "../../lib/files";
import { allowExactAlarms, exactAlarmsAllowed, notificationPermission, requestNotifications } from "../../lib/notify";
import type { NotifyPermission } from "../../lib/notify";
import { pushAvailable, savedPushToken } from "../../lib/push";
import { Banner } from "../Banner";
import { Button } from "../Button";
import { SegmentedControl } from "../SegmentedControl";
import { Slider } from "../Slider";
import { SourceCard } from "../SourceCard";
import { TextField } from "../TextField";
import { Toggle } from "../Toggle";
import { PhoneSourceCard } from "../SourceCard/PhoneSourceCard";
import { phoneSupported } from "../../lib/phoneUsage";
import { useToast } from "../Toast";
import { LegalSheet } from "../Legal";
import type { LegalDocKind } from "../Legal";
import { DeleteDataSheet } from "./DeleteDataSheet";
import { SignInsList } from "./SignInsList";
import { HelpAndFeedback } from "../Help";
import styles from "./SettingsPanel.module.css";

export type SectionId = "pomodoro" | "thresholds" | "sessions" | "checkins" | "blocked" | "notifications" | "sources" | "account" | "privacy" | "help";

export const SECTIONS: { id: SectionId; label: string; icon: Icon }[] = [
  { id: "pomodoro", label: "Pomodoro", icon: Timer },
  { id: "thresholds", label: "Load thresholds", icon: Gauge },
  { id: "sessions", label: "Sessions", icon: HistoryIcon },
  { id: "checkins", label: "Check-ins", icon: MessageCircleQuestion },
  { id: "blocked", label: "Blocked sites", icon: ShieldBan },
  { id: "notifications", label: "Notifications", icon: Bell },
  { id: "sources", label: "Connected sources", icon: Globe },
  { id: "account", label: "Account", icon: User },
  { id: "privacy", label: "Privacy", icon: Lock },
  { id: "help", label: "Help and feedback", icon: CircleHelp },
];

export const sectionDomId = (id: SectionId) => `settings-${id}`;

/** "card": desktop card with the heading inside. "group": phone overline heading above a card. */
type Variant = "card" | "group";

function Section({ id, title, desc, variant, plain = false, children }: { id: SectionId; title: string; desc?: string; variant: Variant; plain?: boolean; children: ReactNode }) {
  const headingId = `${sectionDomId(id)}-title`;
  if (variant === "group") {
    return (
      <section id={sectionDomId(id)} className={styles.group} aria-labelledby={headingId}>
        <h2 id={headingId} className={styles.overline}>
          {title}
        </h2>
        {desc && <p className={styles.groupDesc}>{desc}</p>}
        {plain ? children : <div className={styles.groupCard}>{children}</div>}
      </section>
    );
  }
  return (
    <section id={sectionDomId(id)} className={styles.card} aria-labelledby={headingId} tabIndex={-1}>
      <div>
        <h2 id={headingId} className={styles.title}>
          {title}
        </h2>
        {desc && <p className={styles.desc}>{desc}</p>}
      </div>
      {children}
    </section>
  );
}

const minutesOf = (s: number) => Math.round(s / 60);

export function PomodoroSection({ variant }: { variant: Variant }) {
  const { settings, defaults, update } = useSettings();
  if (!settings || !defaults) return null;
  return (
    <Section id="pomodoro" variant={variant} title="Pomodoro" desc="Focus length adapts to your load (10, 15, 25 or 35 min). Breaks are yours to set.">
      <div className={styles.pair}>
        <Slider
          label="Short break"
          value={minutesOf(settings.short_break_seconds)}
          defaultValue={minutesOf(defaults.short_break_seconds)}
          min={1}
          max={15}
          unit=" min"
          onChange={(v) => update({ short_break_seconds: v * 60 })}
          onReset={() => update({ short_break_seconds: defaults.short_break_seconds })}
        />
        <Slider
          label="Long break"
          value={minutesOf(settings.long_break_seconds)}
          defaultValue={minutesOf(defaults.long_break_seconds)}
          min={5}
          max={40}
          unit=" min"
          help="After every 4 sessions."
          onChange={(v) => update({ long_break_seconds: v * 60 })}
          onReset={() => update({ long_break_seconds: defaults.long_break_seconds })}
        />
      </div>
    </Section>
  );
}

/** "Fit to my usual": thresholds from the student's own last two weeks (GET /timeline/baseline). */
function FitToUsual({ high, fatigue }: { high: number; fatigue: number }) {
  const baseline = useBaseline();
  const { update } = useSettings();
  const toast = useToast();
  if (!baseline) return null;
  const s = baseline.suggested_thresholds;
  if (!baseline.ready || !s) {
    return (
      <p className={styles.fit}>
        After {baseline.needed_minutes / 60} hours of readings over {baseline.needed_days} days, CLR can suggest thresholds that fit how you usually work.
      </p>
    );
  }
  const why = baseline.p90 != null ? ` Over the last ${baseline.window_days} days, 1 in 10 of your minutes was above ${baselinePct(baseline.p90)}.` : "";
  if (!suggestionDiffers(baseline, { high: high / 100, fatigue: fatigue / 100 })) {
    return <p className={styles.fit}>These fit how you usually work.{why}</p>;
  }
  const use = () => {
    update({ high_load_threshold: s.high_load_threshold, fatigue_threshold: s.fatigue_threshold });
    toast.show({
      key: "thresholds-fitted",
      title: "Thresholds fitted to you",
      body: `High load from ${baselinePct(s.high_load_threshold)}, fatigue from ${baselinePct(s.fatigue_threshold)}.`,
      tone: "positive",
      actions: [{ label: "Undo", onClick: () => update({ high_load_threshold: high / 100, fatigue_threshold: fatigue / 100 }) }],
    });
  };
  return (
    <div className={styles.fitRow}>
      <p className={styles.fit}>
        <strong>Fitted to you:</strong> high load from {baselinePct(s.high_load_threshold)}, fatigue from {baselinePct(s.fatigue_threshold)}.{why}
      </p>
      <Button variant="secondary" size="sm" onClick={use}>
        Use these
      </Button>
    </div>
  );
}

export function ThresholdSection({ variant }: { variant: Variant }) {
  const { settings, defaults, update } = useSettings();
  if (!settings || !defaults) return null;
  const high = Math.round(settings.high_load_threshold * 100);
  const fatigue = Math.round(settings.fatigue_threshold * 100);
  // Moving high load pushes the fatigue floor; fatigue always stays at least 1 point above.
  const setHigh = (v: number) => update(v >= fatigue ? { high_load_threshold: v / 100, fatigue_threshold: Math.min(99, v + 1) / 100 } : { high_load_threshold: v / 100 });
  return (
    <Section id="thresholds" variant={variant} title="Load thresholds" desc="Where “high load” and “fatigue” begin for you. Fatigue always sits above high load.">
      <div className={styles.zones} aria-hidden="true">
        <span className={styles.zoneNormal} style={{ flex: high }}>
          Normal · below {high}%
        </span>
        <span data-ctx="shallow_work" className={styles.zoneEdge} style={{ flex: Math.max(fatigue - high, 8) }}>
          High<span className={styles.zonePct}> · {high}%</span>
        </span>
        <span data-ctx="fatigue" className={styles.zoneEdge} style={{ flex: Math.max(100 - fatigue, 8) }}>
          Fatigue<span className={styles.zonePct}> · {fatigue}%</span>
        </span>
      </div>
      <p className="sr-only">
        Normal below {high}%, high from {high}%, fatigue from {fatigue}%.
      </p>
      <div className={styles.pair}>
        <Slider
          label="High load"
          value={high}
          defaultValue={Math.round(defaults.high_load_threshold * 100)}
          min={50}
          max={95}
          unit="%"
          onChange={setHigh}
          onReset={() => setHigh(Math.round(defaults.high_load_threshold * 100))}
        />
        <Slider
          label="Fatigue"
          value={fatigue}
          defaultValue={Math.round(defaults.fatigue_threshold * 100)}
          min={60}
          max={99}
          unit="%"
          blockBelow={high + 1}
          help={`Can’t go below ${high + 1}%.`}
          onChange={(v) => update({ fatigue_threshold: Math.max(v, high + 1) / 100 })}
          onReset={() => update({ fatigue_threshold: Math.max(Math.round(defaults.fatigue_threshold * 100), high + 1) / 100 })}
        />
      </div>
      <FitToUsual high={high} fatigue={fatigue} />
    </Section>
  );
}

export function SessionSection({ variant }: { variant: Variant }) {
  const { settings, defaults, update } = useSettings();
  if (!settings || !defaults) return null;
  return (
    <Section id="sessions" variant={variant} title="Sessions">
      <div className={styles.single}>
        <Slider
          label="Session gap"
          value={settings.session_gap_minutes}
          defaultValue={defaults.session_gap_minutes}
          min={2}
          max={60}
          unit=" min"
          help="Idle longer than this ends a session."
          onChange={(v) => update({ session_gap_minutes: v })}
          onReset={() => update({ session_gap_minutes: defaults.session_gap_minutes })}
        />
      </div>
    </Section>
  );
}

/** How often the app asks "How loaded do you feel?", and how many answers CLR has. */
export function CheckInSection({ variant }: { variant: Variant }) {
  const { settings, update } = useSettings();
  const [total, setTotal] = useState<number | null>(null);
  useEffect(() => {
    let gone = false;
    listCheckIns(1)
      .then((r) => !gone && setTotal(r.total))
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, []);
  if (!settings) return null;
  return (
    <Section
      id="checkins"
      variant={variant}
      title="Check-ins"
      desc="Now asks “How loaded do you feel?” every so often, never during focus. Your answers help CLR estimate your load better."
    >
      <div className={styles.single}>
        <SegmentedControl
          size="sm"
          label="Ask me"
          value={String(settings.check_in_every_minutes) as `${number}`}
          onChange={(v) => update({ check_in_every_minutes: Number(v) })}
          options={CHECK_IN_INTERVALS.map((m) => ({ value: String(m) as `${number}`, label: m === 0 ? "Off" : `Every ${intervalLabel(m)}` }))}
        />
        <p className={styles.desc}>
          {total == null ? "You can also check in any time from Now: “Does this feel right?”." : `${total === 0 ? "No" : total} ${total === 1 ? "answer" : "answers"} so far. You can also check in any time from Now: “Does this feel right?”.`}
        </p>
      </div>
    </Section>
  );
}

const sameList = (a: string[], b: string[]) => a.length === b.length && a.every((s, i) => s === b[i]);

/** The sites focus mode blocks. The browser extension reads this list from the engine. */
export function BlockedSitesSection({ variant }: { variant: Variant }) {
  const { settings, defaults, update } = useSettings();
  const toast = useToast();
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string>();
  // Undo puts a site back into the list as it is then, not as it was.
  const latest = useRef<string[]>([]);
  latest.current = settings?.blocked_sites ?? [];
  if (!settings || !defaults) return null;
  const sites = settings.blocked_sites;

  const add = (e: FormEvent) => {
    e.preventDefault();
    const host = normalizeSite(draft);
    if (!host) return setError("Use a site address, like reddit.com.");
    if (sites.includes(host)) return setError(`${host} is already on your list.`);
    if (sites.length >= MAX_BLOCKED_SITES) return setError(`Your list is full (${MAX_BLOCKED_SITES} sites). Remove one first.`);
    update({ blocked_sites: [...sites, host] });
    setDraft("");
    setError(undefined);
  };

  const remove = (host: string) => {
    const at = sites.indexOf(host);
    update({ blocked_sites: sites.filter((s) => s !== host) });
    toast.show({
      key: "blocked-site-removed",
      title: `Removed ${host}.`,
      actions: [
        {
          label: "Undo",
          onClick: () => {
            const now = latest.current;
            if (now.includes(host)) return;
            update({ blocked_sites: [...now.slice(0, at), host, ...now.slice(at)] });
          },
        },
      ],
    });
  };

  return (
    <Section id="blocked" variant={variant} title="Blocked sites" desc="Focus mode blocks these while “Block distracting tabs” is on. Everything else stays open.">
      <div className={styles.blocked}>
        {sites.length ? (
          <ul className={styles.sites} aria-label="Blocked sites">
            {sites.map((host) => (
              <li key={host} className={styles.site}>
                <span>{host}</span>
                <button type="button" className={styles.siteRemove} aria-label={`Remove ${host}`} onClick={() => remove(host)}>
                  <X size={14} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className={styles.small}>Your list is empty, so focus mode won’t block any sites.</p>
        )}
        <form className={styles.addSite} onSubmit={add} noValidate>
          <TextField
            label="Add a site"
            value={draft}
            onChange={(v) => {
              setDraft(v);
              if (error) setError(undefined);
            }}
            placeholder="reddit.com"
            inputMode="url"
            autoComplete="off"
            error={error}
          />
          <Button type="submit" variant="secondary" icon={Plus}>
            Add
          </Button>
        </form>
        <div className={styles.sitesFoot}>
          <span>{siteCount(sites.length)} on your list</span>
          {!sameList(sites, defaults.blocked_sites) && (
            <Button variant="ghost" size="sm" icon={RotateCcw} onClick={() => update({ blocked_sites: [...defaults.blocked_sites] })}>
              Use the starter list
            </Button>
          )}
        </div>
      </div>
    </Section>
  );
}

export function NotificationSection({ variant }: { variant: Variant }) {
  const { alerts, setAlerts, vibrate, setVibrate, themeChoice, setThemeChoice, textSize, setTextSize } = usePrefs();
  const { thresholds } = useSettings();
  return (
    <Section id="notifications" variant={variant} title="Notifications" desc={variant === "card" ? "On this device." : undefined}>
      <div className={styles.rows}>
        <SystemNotificationsRow />
        <Toggle row label="Break prompts" description="When a Pomodoro ends." checked={alerts.breaks} onChange={(v) => setAlerts({ breaks: v })} />
        {alerts.breaks && <ExactBreaksRow />}
        <Toggle row label="Context changes" description="Deep focus, stuck, recovering." checked={alerts.context} onChange={(v) => setAlerts({ context: v })} />
        <Toggle row label="Overload warnings" description={`When load stays above ${pct(thresholds.fatigue)}. At most every 5 min.`} checked={alerts.overload} onChange={(v) => setAlerts({ overload: v })} />
        {alerts.overload && <TestPushRow />}
        <Toggle row label="Vibrate" description="Haptics on timer buttons and alerts." checked={vibrate} onChange={setVibrate} />
        {variant === "card" && (
          <div className={styles.themeRow}>
            <span className={styles.themeLabel}>
              <Palette size={18} aria-hidden="true" />
              Theme
            </span>
            <ThemeSwitch value={themeChoice} onChange={setThemeChoice} />
          </div>
        )}
        <div className={styles.themeRow}>
          <span className={styles.themeLabel}>
            <ALargeSmall size={18} aria-hidden="true" />
            Text size
          </span>
          <TextSizeSwitch value={textSize} onChange={setTextSize} />
        </div>
      </div>
    </Section>
  );
}

/* Onboarding asks for system notifications on the device it's done on. Other
   devices ask here: the row shows only until this device allows them. */
function SystemNotificationsRow() {
  const [perm, setPerm] = useState<NotifyPermission | null>(null);
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    let live = true;
    void notificationPermission().then((p) => live && setPerm(p));
    return () => {
      live = false;
    };
  }, []);
  if (perm !== "default" && perm !== "denied") return null;
  const allow = async () => {
    setAsking(true);
    await requestNotifications();
    setPerm(await notificationPermission());
    setAsking(false);
  };
  return (
    <div className={styles.permRow}>
      <span className={styles.permText}>
        <span className={styles.permLabel}>System notifications</span>
        <span className={styles.permDesc}>
          {perm === "denied" ? "Blocked on this device. Allow CLR in your phone or browser settings." : "Off on this device, so alerts only show while CLR is open."}
        </span>
      </span>
      {perm === "default" && (
        <Button variant="secondary" size="sm" icon={Bell} loading={asking} loadingLabel="Asking…" onClick={allow}>
          Allow
        </Button>
      )}
    </div>
  );
}

/* Android, with push set up: the engine sends overload warnings with the app
   closed. The row shows once this phone has a push address, to check it works. */
function TestPushRow() {
  const toast = useToast();
  const [ready, setReady] = useState(false);
  const [sending, setSending] = useState(false);
  useEffect(() => {
    let live = true;
    void pushAvailable()
      .then(async (ok) => ok && savedPushToken() !== null && (await getPushStatus()).configured)
      .then((ok) => live && setReady(ok), () => undefined);
    return () => {
      live = false;
    };
  }, []);
  if (!ready) return null;
  const send = async () => {
    setSending(true);
    try {
      const { reached } = await sendTestPush();
      toast.show({
        key: "push",
        title: reached ? "Test notification sent" : "It didn't reach your phone",
        body: reached ? "It should arrive in a few seconds, even with CLR closed." : "Close CLR, open it again and try once more.",
        ...(reached ? {} : { tone: "critical" as const }),
      });
    } catch (e) {
      const limited = e instanceof HttpError && e.status === 429;
      toast.show({ key: "push", title: "Couldn't send it", body: limited ? "Try again in a few minutes." : "Check your connection and try again.", tone: "critical" });
    } finally {
      setSending(false);
    }
  };
  return (
    <div className={styles.permRow}>
      <span className={styles.permText}>
        <span className={styles.permLabel}>Even with CLR closed</span>
        <span className={styles.permDesc}>Overload warnings reach this phone when the app isn't open.</span>
      </span>
      <Button variant="secondary" size="sm" icon={Bell} loading={sending} loadingLabel="Sending…" onClick={send}>
        Test
      </Button>
    </div>
  );
}

/* Android 14 and later: break notifications can arrive a minute or more late
   until the student allows CLR's alarms. The row shows only until they do. */
function ExactBreaksRow() {
  const [allowed, setAllowed] = useState<boolean | null>(true);
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    let live = true;
    void exactAlarmsAllowed().then((a) => live && setAllowed(a));
    return () => {
      live = false;
    };
  }, []);
  if (allowed !== false) return null;
  const allow = async () => {
    setAsking(true);
    setAllowed(await allowExactAlarms());
    setAsking(false);
  };
  return (
    <div className={styles.permRow}>
      <span className={styles.permText}>
        <span className={styles.permLabel}>Breaks on time</span>
        <span className={styles.permDesc}>While CLR is closed, your phone may send break notifications a minute or more late. Allow alarms and reminders for CLR to get them on time.</span>
      </span>
      <Button variant="secondary" size="sm" icon={Bell} loading={asking} loadingLabel="Opening…" onClick={allow}>
        Allow
      </Button>
    </div>
  );
}

export function TextSizeSwitch({ value, onChange }: { value: TextSize; onChange: (v: TextSize) => void }) {
  return (
    <SegmentedControl
      size="sm"
      label="Text size"
      value={String(value) as `${TextSize}`}
      onChange={(v) => onChange(Number(v) as TextSize)}
      options={TEXT_SIZES.map((n) => ({ value: String(n) as `${TextSize}`, label: TEXT_SIZE_LABEL[n] }))}
    />
  );
}

const TEXT_SIZE_LABEL: Record<TextSize, string> = { 100: "Default", 115: "Large", 130: "Larger", 150: "Largest" };

export function ThemeSwitch({ value, onChange }: { value: ThemeChoice; onChange: (v: ThemeChoice) => void }) {
  return (
    <SegmentedControl
      size="sm"
      label="Theme"
      value={value}
      onChange={onChange}
      options={[
        { value: "system", label: "System" },
        { value: "dark", label: "Dark" },
        { value: "light", label: "Light" },
      ]}
    />
  );
}

const KINDS: { kind: SourceKind; recommended?: boolean; optional?: boolean }[] = [
  { kind: "browser", recommended: true },
  { kind: "vscode" },
  { kind: "desktop" },
  { kind: "lms", optional: true },
];

/** The four source cards with their pairing flow, shared by Settings and onboarding. */
export function SourceList({ descriptions }: { descriptions?: Partial<Record<SourceKind, string>> }) {
  const pairing = usePairing();
  const [lastKind, setLastKind] = useState<SourceKind>("browser");
  const connect = (kind: SourceKind) => {
    setLastKind(kind);
    pairing.connect(kind);
  };
  return (
    <>
      {pairing.failed && (
        <Banner tone="critical" title="Couldn't create a pairing code." body="Check your connection." action={{ label: "Retry", onClick: () => connect(lastKind) }} />
      )}
      {pairing.devicesError && !pairing.devices && <Banner tone="critical" title="Couldn't load your sources." body="Try again in a moment." />}
      {KINDS.map(({ kind, recommended, optional }) => (
        <SourceCard
          key={kind}
          kind={kind}
          desc={pairing.stateFor(kind) === "connected" ? undefined : descriptions?.[kind]}
          state={pairing.stateFor(kind)}
          code={pairing.waiting?.kind === kind ? pairing.waiting.code : undefined}
          codeExpiresIn={pairing.waiting?.kind === kind ? pairing.codeExpiresIn : undefined}
          recommended={recommended && pairing.stateFor(kind) !== "connected" && !pairing.countFor(kind)}
          optional={optional}
          connecting={pairing.connecting === kind}
          checking={!pairing.devices && !pairing.devicesError}
          lastSeen={pairing.lastSeen(kind)}
          sending={!!pairing.sending[kind]}
          onConnect={() => connect(kind)}
          count={pairing.countFor(kind)}
          onAddAnother={() => connect(kind)}
          onCancel={pairing.cancel}
          onDisconnect={() => pairing.disconnect(kind)}
        />
      ))}
    </>
  );
}

export function SourcesSection({ variant }: { variant: Variant }) {
  const toast = useToast();
  const url = engineUrlForPlugins();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      toast.show({ title: "Engine address copied." });
    } catch {
      toast.show({ title: "Couldn't copy.", body: url, tone: "critical" });
    }
  };
  return (
    <Section id="sources" variant={variant} plain title="Connected sources" desc="CLR reads how you work, not what you work on.">
      <div className={styles.sources}>
        <SourceList />
        {phoneSupported() && <PhoneSourceCard />}
        <div className={styles.engine}>
          <span>
            Extensions connect to <code>{url}</code>
          </span>
          <Button variant="ghost" size="sm" icon={Copy} onClick={copy}>
            Copy
          </Button>
        </div>
      </div>
    </Section>
  );
}

export function AccountSection({ variant }: { variant: Variant }) {
  const { user, logout } = useAuth();
  const confirmed = !!user?.email_verified_at;
  return (
    <Section id="account" variant={variant} title="Account">
      <div className={styles.account}>
        <span className={styles.avatar} aria-hidden="true">
          {initials(user?.email)}
        </span>
        <span className={styles.who}>
          <b>{user?.email}</b>
          {user?.created_at ? (
            <small>
              Member since {fullDate(user.created_at * 1000)}
              {confirmed && " · Email confirmed"}
            </small>
          ) : null}
        </span>
        <Button variant="secondary" size="sm" icon={LogOut} onClick={logout}>
          Sign out
        </Button>
      </div>
      {user && !confirmed && <ConfirmEmailRow email={user.email} />}
      <SignInsList />
    </Section>
  );
}

/* Not confirmed yet: nothing is blocked, but a reset link can only reach an
   address that works, so say so and offer a new link. */
export function ConfirmEmailRow({ email }: { email: string }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);

  const send = async () => {
    setBusy(true);
    try {
      await sendEmailConfirmation();
      setSent(true);
    } catch (err) {
      const status = err instanceof HttpError ? err.status : 0;
      const body =
        status === 429
          ? "You can send 5 links an hour. Try again later."
          : status === 503
            ? "CLR can't send emails yet. Try again later."
            : "Check your connection and try again.";
      toast.show({ title: "Couldn't send the link.", body, tone: "critical" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.confirmRow}>
      <p className={styles.small} role="status">
        {sent ? (
          <>
            <b>Link sent.</b> Open it from your inbox at {email} within 24 hours. Check spam if it isn't there.
          </>
        ) : (
          <>
            <b>Confirm your email.</b> So CLR can reach you, for example to reset your password.
          </>
        )}
      </p>
      <Button variant="secondary" size="sm" icon={Mail} loading={busy} loadingLabel="Sending…" onClick={send}>
        {sent ? "Send again" : "Send link"}
      </Button>
    </div>
  );
}

export function PrivacySection({ variant }: { variant: Variant }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [doc, setDoc] = useState<LegalDocKind | null>(null);

  const doExport = async () => {
    setBusy(true);
    try {
      const { json, csv } = await exportMyData();
      const day = dateKey(new Date());
      await saveFile(`clr-export-${day}.json`, json, "application/json");
      await saveFile(`clr-timeline-${day}.csv`, csv, "text/csv");
      toast.show({ title: "Your data is ready.", body: "Saved as JSON and CSV.", tone: "positive" });
    } catch (err) {
      const body = err instanceof HttpError && err.status === 429 ? "You can export 10 times an hour. Try again later." : "Check your connection and try again.";
      toast.show({ title: "Couldn't export your data.", body, tone: "critical" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section id="privacy" variant={variant} plain title="Privacy">
      <div className={styles.privacy}>
        <div className={styles.privacyCard}>
          <p className={styles.small}>Download everything CLR has stored about you as JSON and CSV. Your event log keeps the sites and apps you switched to (never the page) for 30 days.</p>
          <Button variant="secondary" icon={Download} block={variant === "group"} loading={busy} loadingLabel="Preparing…" onClick={doExport}>
            Export my data
          </Button>
        </div>
        <div className={styles.dangerCard}>
          <p className={styles.small}>
            <b>Delete my data</b>
            <br />
            <span>Removes everything, including your account.</span>
          </p>
          <Button variant="danger" icon={Trash2} block={variant === "group"} onClick={() => setSheet(true)}>
            Delete my data
          </Button>
        </div>
      </div>
      <p className={styles.legalLinks}>
        Read the{" "}
        <button type="button" className={styles.textLink} onClick={() => setDoc("privacy")}>
          privacy policy
        </button>{" "}
        and{" "}
        <button type="button" className={styles.textLink} onClick={() => setDoc("terms")}>
          terms of use
        </button>
        .
      </p>
      <DeleteDataSheet open={sheet} onClose={() => setSheet(false)} />
      <LegalSheet doc={doc} onClose={() => setDoc(null)} />
    </Section>
  );
}

/** Desktop: the same help and feedback form phones open from More. */
export function HelpSection({ variant }: { variant: Variant }) {
  return (
    <Section id="help" variant={variant} title="Help and feedback" desc="How CLR works, and a way to tell us about a problem or an idea.">
      <HelpAndFeedback />
      <p className={styles.version}>CLR {__APP_VERSION__}</p>
    </Section>
  );
}
