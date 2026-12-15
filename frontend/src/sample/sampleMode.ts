/* Sample mode: the app shows a made-up study session (sampleData.ts) instead of the
   student's own load, so someone with no sources yet can see what CLR does.

   Only reading load and history is answered on the device; nothing is sent to the
   engine. Tasks, timers, settings, sources and the account stay real, and check-ins
   are paused so sample readings never become training labels.

   Turning it on or off reloads the app, so every screen starts again from the right
   data. Started from the empty Now screen ("auto"), it turns itself off when the
   student's own readings start arriving; started from Settings ("manual"), it stays
   until they leave it. Signing out ends it. */

export const SAMPLE_KEY = "clr_sample";
/** Shown once after the app turns sample mode off by itself. */
export const SAMPLE_ENDED_KEY = "clr_sample_ended";

export type SampleStart = "auto" | "manual";

function read(): SampleStart | null {
  try {
    const v = localStorage.getItem(SAMPLE_KEY);
    return v === "auto" || v === "manual" ? v : null;
  } catch {
    return null;
  }
}

/** Read once: turning it on reloads the app (signing out clears it in place). */
let mode = read();

export const isSampleMode = (): boolean => mode !== null;

/** Turns itself off when the student's own readings arrive. */
export const sampleEndsOnRealData = (): boolean => mode === "auto";

function reloadAt(hash: string) {
  window.location.hash = hash;
  window.location.reload();
}

export function startSampleMode(from: SampleStart): void {
  localStorage.setItem(SAMPLE_KEY, from);
  reloadAt("#/now");
}

/** Back to the student's own data. `ownData`: because their readings started. */
export function stopSampleMode(ownData = false): void {
  localStorage.removeItem(SAMPLE_KEY);
  if (ownData) sessionStorage.setItem(SAMPLE_ENDED_KEY, "1");
  reloadAt(ownData ? "#/now" : window.location.hash || "#/now");
}

/** Signing out: forget it without reloading (the sign-in screen is showing). */
export function clearSampleMode(): void {
  mode = null;
  try {
    localStorage.removeItem(SAMPLE_KEY);
  } catch {
    /* storage blocked: nothing stored */
  }
}
