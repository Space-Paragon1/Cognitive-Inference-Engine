/* Who sees onboarding. Finishing it is kept on the account (`onboarded_at`), so
   once it's done on one device no other device shows it. New accounts (under a
   day old) that haven't finished it go through it; older accounts never do.
   This device also remembers it (clr_onboarded), in case telling the engine
   fails: it isn't shown here again, and the engine is told at the next sign-in. */
import type { AuthUser } from "../types";

const DONE_KEY = "clr_onboarded";
export const STEP_KEY = "clr_onboarding_step";
const NEW_ACCOUNT_SECONDS = 86400;

function doneIds(): number[] {
  try {
    const v = JSON.parse(localStorage.getItem(DONE_KEY) ?? "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

export function onboardingDue(user: AuthUser, doneHere = doneIds(), now = Date.now()): boolean {
  if (user.onboarded_at != null || doneHere.includes(user.id)) return false;
  return now / 1000 - user.created_at < NEW_ACCOUNT_SECONDS;
}

/** Finished on this device, but the account doesn't say so yet (an older app, or the request failed). */
export function accountMissesOnboarded(user: AuthUser, doneHere = doneIds()): boolean {
  return user.onboarded_at == null && doneHere.includes(user.id);
}

export function markOnboardedHere(id: number) {
  try {
    localStorage.setItem(DONE_KEY, JSON.stringify([...new Set([...doneIds(), id])]));
    sessionStorage.removeItem(STEP_KEY);
  } catch {
    /* storage blocked: the account still records it */
  }
}
