/* "Help CLR learn" on Now: invites students who left check-ins off to turn them
   on (lib/checkIn.ts → inviteDue says when). */
import { useCallback, useEffect, useState } from "react";
import { useToast } from "../components/Toast";
import { INVITE_EVERY, INVITE_MAX, inviteDue, readInvite, writeInvite } from "../lib/checkIn";
import type { InviteState } from "../lib/checkIn";
import { isSampleMode } from "../sample/sampleMode";
import { useGaugeState } from "./LiveState";
import { useSettings } from "./SettingsState";
import { useTimer } from "./TimerState";

export interface InviteApi {
  show: boolean;
  accept: () => void;
  dismiss: () => void;
}

export function useCheckInInvite(): InviteApi {
  const { settings, update } = useSettings();
  const g = useGaugeState();
  const timer = useTimer();
  const toast = useToast();
  const [state, setState] = useState<InviteState | null>(readInvite);
  const [now, setNow] = useState(() => Date.now());

  const every = settings ? settings.check_in_every_minutes : null;
  const sample = isSampleMode();

  // Start the clock the first time CLR could invite: check-ins off, with real data.
  useEffect(() => {
    if (every !== 0 || sample || state) return;
    const first = { firstSeen: Date.now(), dismissedAt: null, dismissals: 0 };
    writeInvite(first);
    setState(first);
  }, [every, sample, state]);

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(id);
  }, []);

  const save = useCallback((next: InviteState) => {
    writeInvite(next);
    setState(next);
  }, []);

  const show =
    every != null &&
    inviteDue({
      every,
      live: g.load != null && g.status === "live",
      focusing: !!timer.focus?.active || timer.pomodoro?.phase === "work",
      sample,
      state,
      now,
    });

  const accept = useCallback(() => {
    if (state) save({ ...state, dismissals: INVITE_MAX });
    update({ check_in_every_minutes: INVITE_EVERY });
    toast.show({
      title: "CLR will ask about once an hour.",
      body: "Never during focus. Change it in Settings → Check-ins.",
      actions: [{ label: "Undo", onClick: () => update({ check_in_every_minutes: 0 }) }],
    });
  }, [state, save, update, toast]);

  const dismiss = useCallback(() => {
    if (state) save({ ...state, dismissedAt: Date.now(), dismissals: state.dismissals + 1 });
  }, [state, save]);

  return { show, accept, dismiss };
}
