import { lazy, Suspense, useEffect, useState } from "react";
import { useAuth } from "./auth/AuthContext";
import { LegalPage } from "./components/Legal";
import type { LegalDocKind } from "./components/Legal";
import { LoginPage, SESSION_EXPIRED_KEY } from "./components/LoginPage";
import { Alerts } from "./components/Alerts";
import { AppShell, useLayout } from "./components/Shell";
import { Spinner } from "./components/Spinner";
import { ToastProvider, useToast } from "./components/Toast";
import { exitApp, useHardwareBack } from "./lib/backStack";
import { confirmationMessage, useEmailConfirmation } from "./lib/emailConfirmation";
import type { Confirmation } from "./lib/emailConfirmation";
import { navigate, parentRoute, useRoute } from "./lib/router";
import { DirectivesProvider } from "./live/DirectivesState";
import { LiveStateProvider, useLive } from "./live/LiveState";
import { PrefsProvider, usePrefs } from "./live/PrefsState";
import { SettingsProvider } from "./live/SettingsState";
import { TasksProvider } from "./live/TasksState";
import { TimerProvider } from "./live/TimerState";
import { FocusScreen } from "./screens/Focus/FocusScreen";
import { NowScreen } from "./screens/Now/NowScreen";
import { TasksScreen } from "./screens/Tasks/TasksScreen";
import { SettingsScreen } from "./screens/Settings/SettingsScreen";
import { MoreScreen } from "./screens/More/MoreScreen";
import { Onboarding } from "./screens/Onboarding/Onboarding";
import { accountMissesOnboarded, onboardingDue } from "./lib/onboarding";
import type { Route } from "./types/ui";
import styles from "./App.module.css";

// History and Insights carry the charts (Recharts is most of the bundle), so they load
// on demand and are fetched in the background once the app is idle.
const loadHistory = () => import("./screens/History/HistoryScreen");
const loadInsights = () => import("./screens/Insights/InsightsScreen");
const HistoryScreen = lazy(() => loadHistory().then((m) => ({ default: m.HistoryScreen })));
const InsightsScreen = lazy(() => loadInsights().then((m) => ({ default: m.InsightsScreen })));

/* Web pages that work without the app: deleting an account (/delete-account),
   the privacy policy (/privacy) and the terms (/terms), for the store listings.
   The web server answers every path with the app; the phone apps are always at /. */
const PATH = window.location.pathname.replace(/\/+$/, "");
const DELETE_PAGE = PATH === "/delete-account";
const LEGAL_PAGE: LegalDocKind | null = PATH === "/privacy" ? "privacy" : PATH === "/terms" ? "terms" : null;

export default function App() {
  const { user, loading } = useAuth();
  const confirmation = useEmailConfirmation();
  if (LEGAL_PAGE) {
    return (
      <PrefsProvider>
        <LegalPage doc={LEGAL_PAGE} />
      </PrefsProvider>
    );
  }
  if (loading) {
    return (
      <div className={styles.boot} role="status" aria-label="Loading">
        <Spinner size={24} />
      </div>
    );
  }
  // Preferences are per device, not per account, and the theme (with the Android
  // status bar that follows it) has to work on the sign-in screen too.
  return (
    <PrefsProvider>
      <ToastProvider>
        {user && confirmation && <ConfirmationToast confirmation={confirmation} />}
        {DELETE_PAGE ? (
          <LoginPage deletePage />
        ) : user ? (
          <LiveStateProvider key={user.id}>
            <SettingsProvider>
              <TimerProvider>
                <TasksProvider>
                  <DirectivesProvider>
                    <SignedIn />
                  </DirectivesProvider>
                </TasksProvider>
              </TimerProvider>
            </SettingsProvider>
          </LiveStateProvider>
        ) : (
          <LoginPage confirmation={confirmation} />
        )}
      </ToastProvider>
    </PrefsProvider>
  );
}

/* Outcomes already shown: effects can run twice (React's development checks,
   or the toast remounting), and each outcome is said once. */
const toldConfirmations = new WeakSet<Confirmation>();

/** Signed in when a confirmation link was opened: say how it went, once. */
function ConfirmationToast({ confirmation }: { confirmation: Confirmation }) {
  const toast = useToast();
  const { refreshUser } = useAuth();
  useEffect(() => {
    const message = confirmationMessage(confirmation, true);
    if (!message || toldConfirmations.has(confirmation)) return;
    toldConfirmations.add(confirmation);
    toast.show(message);
    if (confirmation.status === "confirmed") void refreshUser();
    // Once per outcome; toast and refreshUser don't change what to say.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [confirmation]);
  return null;
}

function SignedIn() {
  const { user, logout, finishOnboarding } = useAuth();
  const authFailed = useLive((s) => s.authFailed);
  const [onboarding, setOnboarding] = useState(() => !!user && onboardingDue(user));
  const { refreshDnd } = usePrefs();

  // Finished on this device before it was kept on the account (or telling the
  // engine failed): tell it now, so other devices skip onboarding too.
  useEffect(() => {
    if (user && accountMissesOnboarded(user)) void finishOnboarding();
  }, [user, finishOnboarding]);

  // Do Not Disturb follows the account: read it on sign-in and whenever the app
  // comes back to the front, in case another device changed it.
  useEffect(() => {
    refreshDnd();
    const onVisible = () => {
      if (document.visibilityState === "visible") refreshDnd();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refreshDnd]);

  // The socket refused our token (4001): the session has ended on the engine.
  useEffect(() => {
    if (!authFailed) return;
    try {
      sessionStorage.setItem(SESSION_EXPIRED_KEY, "1");
    } catch {
      /* storage blocked */
    }
    logout();
  }, [authFailed, logout]);

  if (onboarding && user) {
    return (
      <Onboarding
        onDone={() => {
          void finishOnboarding();
          navigate("now", null, { replace: true });
          setOnboarding(false);
        }}
      />
    );
  }
  return <MainApp />;
}

function MainApp() {
  const { route, sub } = useRoute();
  const layout = useLayout();
  const mobile = layout === "mobile";

  useAndroidBack(route, sub, mobile);

  useEffect(() => {
    const idle = window.requestIdleCallback ?? ((fn: () => void) => window.setTimeout(fn, 2000));
    idle(() => {
      void loadHistory();
      void loadInsights();
    });
  }, []);

  // More is the phone's overflow tab; wider layouts have everything in the sidebar.
  useEffect(() => {
    if (!mobile && route === "more") navigate("now", null, { replace: true });
  }, [mobile, route]);

  return (
    <>
      <AppShell route={route} sub={sub}>
        {/* On phones each History level (list, session, event log) is its own page. */}
        <Suspense
          fallback={
            <div className={styles.screenLoading} role="status" aria-label="Loading">
              <Spinner size={24} />
            </div>
          }
        >
          <Screen key={mobile && route === "history" ? `${route}/${sub ?? ""}` : route} route={route} sub={sub} />
        </Suspense>
      </AppShell>
      <Alerts />
    </>
  );
}

function Screen({ route, sub }: { route: Route; sub: string | null }) {
  switch (route) {
    case "now":
      return <NowScreen />;
    case "focus":
      return <FocusScreen />;
    case "tasks":
      return <TasksScreen />;
    case "history":
      return <HistoryScreen sub={sub} />;
    case "insights":
      return <InsightsScreen />;
    case "settings":
      return <SettingsScreen sub={sub} />;
    case "more":
      return <MoreScreen />;
  }
}

/** Android back: close a sheet, then pop a sub-page, then go to Now; from Now, exit. */
function useAndroidBack(route: Route, sub: string | null, mobile: boolean) {
  useHardwareBack(() => {
    const parent = parentRoute(route, mobile, sub);
    if (parent) navigate(parent.route, parent.sub, { replace: true });
    else if (route !== "now") navigate("now", null, { replace: true });
    else exitApp();
  });
}
