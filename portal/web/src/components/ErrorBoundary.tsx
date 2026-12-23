// A script error: "Something went wrong on this screen" with "Reload" (web.md, section 10).
// Nothing typed is sent anywhere.

// The error is kept in the page only; nothing is reported to any address.
import { Component, type ReactNode } from "react";

interface State {
  failed: boolean;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="full-page" role="alert">
        <p>Something went wrong on this screen</p>
        <button type="button" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}
