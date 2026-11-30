import { Component, type ReactNode } from "react";

type Props = { children: ReactNode };
type State = { hasError: boolean };

export default class AppErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        <main className="app-error" role="alert" aria-labelledby="app-error-title">
          <p className="eyebrow">TREVYQO</p>
          <h1 id="app-error-title">Something went wrong.</h1>
          <p>The page could not be displayed. Reload to start a fresh session.</p>
          <button type="button" onClick={() => window.location.reload()}>Reload application</button>
        </main>
      );
    }

    return this.props.children;
  }
}
