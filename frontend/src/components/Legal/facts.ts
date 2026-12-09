/* The facts the privacy policy and terms depend on that only the person running
   CLR can supply. Until every one is filled in and `approved` is set, both
   documents say they are a draft and show each gap highlighted. */
import { Capacitor } from "@capacitor/core";

export interface LegalFacts {
  /** Who runs CLR and is responsible for the data: a person's or a company's name. */
  operator: string | null;
  /** Where to write about privacy, deletion or the terms (an email address). */
  contact: string | null;
  /** The youngest age CLR is for. */
  minimumAge: number;
  /** Whose law governs the terms, like "England and Wales". */
  governingLaw: string | null;
  /** Where Railway runs the engine and database, like "the United States". */
  serverRegion: string | null;
  /** The service that sends password-reset emails. */
  emailProvider: string | null;
  /** How many days database backups are kept; 0 when there are none. */
  backupDays: number | null;
  /** The day these versions take effect, YYYY-MM-DD. */
  effective: string | null;
  /** Set once the text has been reviewed and approved. */
  approved: boolean;
}

/* PLACEHOLDERS, filled in on 9 December 2026 so the pages read in full. Review
   every one before launch (ROADMAP, Phase 9), then set `effective` and `approved`:
   - operator: the name in LICENSE. A company name instead, if CLR gets one.
   - contact: a Gmail address for CLR; a role address on CLR's own domain later.
   - governingLaw: says no state; name the one you want.
   - serverRegion: check Railway → each service → Settings → Region.
   - emailProvider: Resend; change it if you pick Postmark.
   - backupDays: 30 covers Railway's daily and weekly backups; monthly ones keep 3 months. */
export const FACTS: LegalFacts = {
  operator: "Alex Chidera Umeasalugo",
  contact: "alexaumeasa4dev@gmail.com",
  minimumAge: 13,
  governingLaw: "the United States and of the US state where CLR's operator lives",
  serverRegion: "the United States",
  emailProvider: "Resend",
  backupDays: 30,
  effective: null,
  approved: false,
};

/** The facts still to fill in, by name. */
export function missingFacts(f: LegalFacts = FACTS): (keyof LegalFacts)[] {
  return (Object.keys(f) as (keyof LegalFacts)[]).filter((k) => f[k] === null);
}

export function isDraft(f: LegalFacts = FACTS): boolean {
  return !f.approved || missingFacts(f).length > 0;
}

/** The web app, for links that must also work from the phone apps (whose own
    pages aren't on the web). Change it here if CLR moves to its own domain. */
export const WEB_URL = "https://pretty-grace-production-e75e9439.up.railway.app";

export function publicUrl(path: string): string {
  return Capacitor.isNativePlatform() ? `${WEB_URL}${path}` : path;
}

export type LegalDocKind = "privacy" | "terms";

export const DOC_TITLES: Record<LegalDocKind, string> = {
  privacy: "Privacy policy",
  terms: "Terms of use",
};

export const DOC_PATHS: Record<LegalDocKind, string> = {
  privacy: "/privacy",
  terms: "/terms",
};
