/* Opening the link in the email that confirms an account's address
   (`?verify_token=`). It works signed in or out: the link is the proof. The
   token leaves the address bar straight away, so it isn't left in history. */
import { useEffect, useState } from "react";
import { HttpError, confirmEmail } from "../api/client";

export type Confirmation =
  | { status: "checking" }
  | { status: "confirmed"; email: string; at: number }
  | { status: "expired" }
  | { status: "failed" };

export function readConfirmToken(search: string = window.location.search): string | null {
  const token = new URLSearchParams(search).get("verify_token");
  return token && token.trim() ? token.trim() : null;
}

function clearConfirmToken() {
  const url = new URL(window.location.href);
  url.searchParams.delete("verify_token");
  window.history.replaceState(null, "", url.pathname + url.search + url.hash);
}

/** What happened to a confirmation link this page was opened with, if any. */
export function useEmailConfirmation(): Confirmation | null {
  const [token] = useState(readConfirmToken);
  const [result, setResult] = useState<Confirmation | null>(token ? { status: "checking" } : null);

  useEffect(() => {
    if (!token) return;
    clearConfirmToken();
    let live = true;
    confirmEmail(token)
      .then((r) => live && setResult({ status: "confirmed", email: r.email, at: r.email_verified_at }))
      .catch((e) => live && setResult({ status: e instanceof HttpError && e.status === 400 ? "expired" : "failed" }));
    return () => {
      live = false;
    };
  }, [token]);

  return result;
}

/** The words for each outcome, signed in (a toast) or out (a banner). */
export function confirmationMessage(c: Confirmation, signedIn: boolean): { title: string; body: string; tone: "positive" | "caution" | "critical" } | null {
  switch (c.status) {
    case "confirmed":
      return { title: "Your email is confirmed.", body: signedIn ? `CLR can reach you at ${c.email}.` : "Sign in to carry on.", tone: "positive" };
    case "expired":
      return {
        title: "That confirmation link has expired.",
        body: signedIn ? "Send a new one from Settings, under Account." : "Sign in and send a new one from Settings, under Account.",
        tone: "caution",
      };
    case "failed":
      return { title: "Couldn't confirm your email.", body: "Check your connection and open the link again.", tone: "critical" };
    default:
      return null;
  }
}
