import React from "react";
import ReactDOM from "react-dom/client";
import { Capacitor } from "@capacitor/core";
import "@fontsource/geist/400.css";
import "@fontsource/geist/500.css";
import "@fontsource/geist/600.css";
import "@fontsource/geist-mono/500.css";
import "./styles/tokens.css";
import "./styles/global.css";
import "./mobile.css";
import { AuthProvider } from "./auth/AuthContext";
import App from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { installErrorReports } from "./lib/errorReports";

function boot() {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <ErrorBoundary>
        <AuthProvider>
          <App />
        </AuthProvider>
      </ErrorBoundary>
    </React.StrictMode>
  );
}

// Crashes are reported to the engine (lib/errorReports.ts); not while developing.
if (import.meta.env.PROD) installErrorReports();

// Dev-only mock engine (VITE_MOCK=1 npm run dev); dropped from production builds.
if (import.meta.env.DEV && import.meta.env.VITE_MOCK === "1") {
  import("./dev/mockEngine").then(boot);
} else {
  boot();
}

// The web app works offline and can be installed (sw/sw.js). The Android and iOS apps
// already carry their files, so they don't register one.
if (import.meta.env.PROD && !Capacitor.isNativePlatform() && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      /* Not supported here (private window, http): the app works without it. */
    });
  });
}


// In the Android and iOS apps, pinch and double-tap zoom are off, as in a native app.
// Otherwise iOS holds every tap for about 350 ms to see whether a second tap follows.
// The web app keeps zoom.
if (Capacitor.isNativePlatform()) {
  document
    .querySelector('meta[name="viewport"]')
    ?.setAttribute("content", "width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover");
}
