/* The last resort: if a screen fails while drawing, the student sees what happened
   and a way back instead of a blank page, and the crash is reported. Their data is
   on the engine, so reloading loses nothing. */
import { Component, type ErrorInfo, type ReactNode } from "react";
import { RefreshCw } from "lucide-react";
import { reportError } from "../../lib/errorReports";
import { Button } from "../Button";
import { EmptyState } from "../EmptyState";

interface State {
  failed: boolean;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, _info: ErrorInfo) {
    reportError(error);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main style={{ minHeight: "100dvh", display: "grid", placeItems: "center", padding: "var(--space-6)" }}>
        <EmptyState
          tone="critical"
          level={2}
          icon={RefreshCw}
          title="Something went wrong on our side."
          body="CLR hit a problem showing this screen. Your data is safe. Reloading usually fixes it."
          actions={
            <Button icon={RefreshCw} onClick={() => location.reload()}>
              Reload
            </Button>
          }
        />
      </main>
    );
  }
}
