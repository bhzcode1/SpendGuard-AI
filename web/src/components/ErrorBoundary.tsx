import { Component, type ErrorInfo, type ReactNode } from "react";

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || "Unexpected rendering error." };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("SpendGuard UI boundary caught error:", error, info.componentStack);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24, background: "var(--bg)" }}>
          <div className="card" style={{ maxWidth: 440, textAlign: "center" }}>
            <h2 style={{ marginBottom: 8 }}>Something went wrong</h2>
            <p className="card-sub" style={{ marginBottom: 18 }}>{this.state.message}</p>
            <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
              Reload SpendGuard AI
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
