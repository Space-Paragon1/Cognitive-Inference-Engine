/* What the sign-in screen should say after the app signs out by itself. Kept
   in sessionStorage, so a reload in between still shows it. */

/** The engine ended the sign-in (signed out elsewhere, expired, password reset). */
export const SESSION_EXPIRED_KEY = "clr_session_expired";
/** Set by Settings when the account has just been deleted. */
export const ACCOUNT_DELETED_KEY = "clr_account_deleted";

export function noteSessionExpired(): void {
  try {
    sessionStorage.setItem(SESSION_EXPIRED_KEY, "1");
  } catch {
    /* storage blocked */
  }
}
