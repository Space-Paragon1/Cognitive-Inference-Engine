import { useState } from "react";
import { CalendarClock, Check, PenLine, ShieldCheck } from "lucide-react";
import { useSettings } from "../../live/SettingsState";
import { useTimer } from "../../live/TimerState";
import { navigate } from "../../lib/router";
import { BLOCK_LENGTHS, blockEnd, dateRange, leftText, sitesText, untilText } from "../../lib/siteBlock";
import type { BlockLength } from "../../lib/siteBlock";
import { BottomSheet } from "../BottomSheet";
import { Button } from "../Button";
import { Card } from "../Card";
import { SegmentedControl } from "../SegmentedControl";
import { TextField } from "../TextField";
import { useToast } from "../Toast";
import styles from "./SiteBlockCard.module.css";

const WHERE = "Covered in every browser with the CLR extension, even offline. No passes.";

const title = (
  <>
    <CalendarClock size={18} className={styles.accent} aria-hidden="true" />
    Block sites for longer
  </>
);

/** Sites kept away for days or months, focus session or not. */
export function SiteBlockCard() {
  const t = useTimer();
  const block = t.siteBlock;
  const [editing, setEditing] = useState(false);
  const [ending, setEnding] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  if (block && !editing) {
    const now = Date.now();
    const until = (block.until ?? 0) * 1000;
    const start = Math.min((block.started_at ?? now / 1000) * 1000, now);
    const done = until > start ? Math.min(1, (now - start) / (until - start)) : 0;
    const end = async () => {
      setBusy(true);
      try {
        await t.endSiteBlock();
        setEnding(false);
        toast.show({ key: "site-block", title: `${sitesText(block.sites)} can be opened again.`, tone: "positive" });
      } catch {
        toast.show({ key: "site-block", title: "Couldn't end the block", body: "Check your connection and try again.", tone: "critical" });
      } finally {
        setBusy(false);
      }
    };
    return (
      <Card
        title={title}
        titleId="siteblock-title"
        meta={
          <span className={styles.on} data-tone="positive">
            <Check size={12} aria-hidden="true" />
            On
          </span>
        }
      >
        <div className={styles.body}>
          <p className={styles.left}>
            <span className={styles.big}>{leftText(until - now)}</span>
            <span className={styles.muted}>Blocked until {untilText(until, now)}</span>
          </p>
          <div
            className={styles.bar}
            role="progressbar"
            aria-label="Site block"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(done * 100)}
            aria-valuetext={leftText(until - now)}
          >
            <span style={{ width: `${(done * 100).toFixed(1)}%` }} />
          </div>
          <ul className={styles.sites} aria-label="Blocked sites">
            {block.sites.map((host) => (
              <li key={host} className={styles.site}>
                <ShieldCheck size={12} aria-hidden="true" />
                {host}
              </li>
            ))}
          </ul>
          <p className={styles.note}>{WHERE}</p>
          <div className={styles.actions}>
            <Button variant="secondary" icon={PenLine} onClick={() => setEditing(true)}>
              Change
            </Button>
            <Button variant="ghost" onClick={() => setEnding(true)}>
              End early
            </Button>
          </div>
        </div>
        <BottomSheet
          open={ending}
          title="End the block early?"
          onClose={() => setEnding(false)}
          actions={
            <>
              <Button variant="secondary" onClick={() => setEnding(false)}>
                Keep the block
              </Button>
              <Button variant="danger" loading={busy} loadingLabel="Ending…" onClick={end}>
                End block
              </Button>
            </>
          }
        >
          <p className={styles.sheetText}>
            {sitesText(block.sites)} {block.sites.length === 1 ? "opens" : "open"} again right away. You chose to keep {block.sites.length === 1 ? "it" : "them"} away until {untilText(until, now)}.
          </p>
        </BottomSheet>
      </Card>
    );
  }

  return <BlockForm editing={editing ? block : null} onDone={() => setEditing(false)} />;
}

/** Choose the sites and how long. With `editing`, changes the running block. */
function BlockForm({ editing, onDone }: { editing: ReturnType<typeof useTimer>["siteBlock"]; onDone: () => void }) {
  const t = useTimer();
  const { settings } = useSettings();
  const toast = useToast();
  const list = settings?.blocked_sites ?? t.focus?.blocked_sites ?? [];
  // The student's list, plus any site of the running block that has left it since.
  const sites = [...list, ...(editing?.sites ?? []).filter((s) => !list.includes(s))];
  const [chosen, setChosen] = useState<Set<string>>(new Set(editing?.sites ?? []));
  const [length, setLength] = useState<BlockLength>(editing ? "date" : "week");
  const [date, setDate] = useState(() => {
    const end = editing?.until ? new Date(editing.until * 1000 - 1) : new Date(Date.now() + 30 * 864e5);
    return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}-${String(end.getDate()).padStart(2, "0")}`;
  });
  const [busy, setBusy] = useState(false);
  const now = new Date();
  const range = dateRange(now);
  const end = blockEnd(length, now, date);
  const dateError = length === "date" && end == null ? "Choose a day from tomorrow to a year from now." : undefined;
  const picked = sites.filter((s) => chosen.has(s));
  const ready = picked.length > 0 && end != null;

  const toggle = (site: string) =>
    setChosen((c) => {
      const next = new Set(c);
      if (next.has(site)) next.delete(site);
      else next.add(site);
      return next;
    });

  const save = async () => {
    if (!ready || end == null) return;
    setBusy(true);
    try {
      await t.setSiteBlock(picked, end);
      onDone();
      toast.show({
        key: "site-block",
        title: `${sitesText(picked)} blocked until ${untilText(end)}.`,
        tone: "positive",
        actions: editing ? undefined : [{ label: "Undo", onClick: () => void t.endSiteBlock().catch(() => undefined) }],
      });
    } catch {
      toast.show({ key: "site-block", title: editing ? "Couldn't change the block" : "Couldn't block those sites", body: "Check your connection and try again.", tone: "critical" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={title} titleId="siteblock-title">
      <div className={styles.body}>
        <p className={styles.intro}>Keep sites away for days or months, focus session or not.</p>
        <div className={styles.field}>
          <span className={styles.label} id="siteblock-sites">
            Sites
          </span>
          {sites.length ? (
            <div className={styles.choices} role="group" aria-labelledby="siteblock-sites">
              {sites.map((site) => (
                <button key={site} type="button" className={styles.choice} aria-pressed={chosen.has(site)} onClick={() => toggle(site)}>
                  {chosen.has(site) && <Check size={14} aria-hidden="true" />}
                  {site}
                </button>
              ))}
            </div>
          ) : (
            <span className={styles.muted}>No sites on your list.</span>
          )}
          <div>
            <Button variant="ghost" size="sm" icon={PenLine} onClick={() => navigate("settings", "blocked")}>
              Add a site to your list
            </Button>
          </div>
        </div>
        <div className={styles.field}>
          <span className={styles.label}>How long</span>
          <SegmentedControl options={BLOCK_LENGTHS} value={length} onChange={setLength} label="How long" />
          {length === "date" && <TextField label="Last day blocked" type="date" value={date} onChange={setDate} min={range.min} max={range.max} error={dateError} />}
        </div>
        <p className={styles.note}>
          {picked.length && end != null ? `Blocks ${sitesText(picked)} until ${untilText(end)}. ` : "Choose at least one site. "}
          {WHERE}
        </p>
        <div className={styles.actions}>
          <Button variant="secondary" loading={busy} loadingLabel="Saving…" disabled={!ready} onClick={save}>
            {editing ? "Save changes" : "Block sites"}
          </Button>
          {editing && (
            <Button variant="ghost" onClick={onDone}>
              Cancel
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
